"""The close routes offline: FastAPI TestClient over the real close graph (FakeGateway, MemorySaver, MemoryLedger)."""

from __future__ import annotations

from uuid import UUID

import fakeredis
import pytest
from fastapi.testclient import TestClient
from finance_agents import db
from finance_agents.api import app as api
from finance_agents.api import dependencies
from finance_agents.authz.group_cache import GroupCache
from finance_agents.close import wiring
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry, demo_source
from finance_agents.gateway import FakeGateway
from finance_agents.guardrails import ratelimit
from finance_agents.harness import identity
from finance_agents.harness.devtoken import DEV_USERS, mint
from langgraph.checkpoint.memory import MemorySaver

ORGS = {"acme": UUID("00000000-0000-0000-0000-000000000001"), "globex": UUID("00000000-0000-0000-0000-000000000002")}
BODY = {"entity": "acme-us", "period": "2026-11"}


async def _noop(*a, **kw):
    return None


@pytest.fixture
def client(monkeypatch):
    async def org(slug: str) -> UUID:
        return ORGS[slug]

    async def groups_of(org_id: UUID, user_id: str) -> dict[str, list[str]]:
        return DEV_USERS[user_id]

    monkeypatch.setattr(ratelimit.LIMITER, "_client", fakeredis.aioredis.FakeRedis())
    monkeypatch.setattr(db, "pool", _noop)
    monkeypatch.setattr(db, "close_pool", _noop)
    groups = GroupCache(fakeredis.aioredis.FakeRedis(), resolver=groups_of)

    async def verify(token: str):
        return await identity.verify_token(token, org_resolver=org, groups=groups)

    monkeypatch.setattr(dependencies, "verify_token", verify)
    ledger = MemoryLedger()
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=demo_source, ledger=ledger),
        checkpointer=MemorySaver(),
        books=demo_source,
        ledger=ledger,
    )
    with TestClient(api.app) as c:
        yield c
    wiring.configure()


def _auth(user: str, org: str = "acme") -> dict[str, str]:
    return {"Authorization": f"Bearer {mint(user, org)}"}


def _start(client, user: str = "alice") -> dict:
    r = client.post("/close", json=BODY, headers=_auth(user))
    assert r.status_code == 200
    return r.json()


def _ids(started: dict) -> list[str]:
    return [e["id"] for e in started["package"]["entries"]]


def test_run_returns_a_package_awaiting_approval(client):
    started = _start(client)
    assert started["status"] == "awaiting_approval" and started["thread_id"].startswith("close-")
    assert len(started["package"]["entries"]) == 3 and started["package"]["prepared_by"] == "alice"
    assert client.get(f"/close/{started['thread_id']}", headers=_auth("carol")).json() == started


def test_a_different_admin_approves_and_the_period_closes(client):
    started = _start(client)
    r = client.post(f"/close/{started['thread_id']}/decide", json={"approved": _ids(started)}, headers=_auth("carol"))
    assert r.status_code == 200 and r.json()["status"] == "closed"
    assert {p["ok"] for p in r.json()["report"]["posted"]} == {True}


def test_the_preparer_deciding_is_403_and_the_package_still_waits(client):
    started = _start(client, "carol")  # the admin prepares, then tries to approve her own entries
    r = client.post(f"/close/{started['thread_id']}/decide", json={"approved": _ids(started)}, headers=_auth("carol"))
    assert r.status_code == 403 and r.json()["detail"]["code"] == "preparer_cannot_decide"
    assert client.get(f"/close/{started['thread_id']}", headers=_auth("carol")).json()["status"] == "awaiting_approval"


def test_a_viewer_who_rejects_everything_is_403_and_the_controller_still_closes(client):
    started = _start(client)
    url = f"/close/{started['thread_id']}/decide"
    body = {"rejected": {i: "no" for i in _ids(started)}}
    r = client.post(url, json=body, headers=_auth("bob"))
    assert r.status_code == 403 and r.json()["detail"]["code"] == "not_permitted_to_decide"
    assert client.get(f"/close/{started['thread_id']}", headers=_auth("carol")).json()["status"] == "awaiting_approval"
    r = client.post(url, json={"approved": _ids(started)}, headers=_auth("carol"))
    assert r.status_code == 200 and r.json()["status"] == "closed"


def test_a_contradictory_or_unknown_decision_is_422_and_the_package_still_waits(client):
    started = _start(client)
    url, ids = f"/close/{started['thread_id']}/decide", _ids(started)
    both = client.post(url, json={"approved": ids, "rejected": {ids[0]: "no"}}, headers=_auth("carol"))
    twice = client.post(url, json={"approved": [ids[0], ids[0]]}, headers=_auth("carol"))
    assert both.status_code == twice.status_code == 422  # the body model refuses these before the graph is asked
    unknown = client.post(url, json={"approved": ["je_not_in_the_package"]}, headers=_auth("carol"))
    assert unknown.status_code == 422 and unknown.json()["detail"]["code"] == "invalid_decision"
    assert client.get(f"/close/{started['thread_id']}", headers=_auth("carol")).json()["status"] == "awaiting_approval"
    assert client.post(url, json={"approved": ids}, headers=_auth("carol")).json()["status"] == "closed"


def test_a_partial_decision_is_422_and_the_rest_can_still_be_decided_on_the_thread(client):
    started = _start(client)
    url, ids = f"/close/{started['thread_id']}/decide", _ids(started)
    partial = client.post(url, json={"approved": ids[:1]}, headers=_auth("carol"))
    assert partial.status_code == 422 and partial.json()["detail"]["code"] == "invalid_decision"
    assert "not decided" in partial.json()["detail"]["message"]
    assert client.get(f"/close/{started['thread_id']}", headers=_auth("carol")).json()["status"] == "awaiting_approval"
    assert client.post(url, json={"approved": ids}, headers=_auth("carol")).json()["status"] == "closed"


def test_another_organization_gets_the_unknown_threads_404(client):
    started = _start(client)
    thread = started["thread_id"]
    stranger = _auth("carol", "globex")
    unknown = client.get("/close/close-nope", headers=_auth("carol"))
    assert unknown.status_code == 404
    other = client.get(f"/close/{thread}", headers=stranger)
    assert other.status_code == 404 and other.json() == unknown.json()
    assert client.post(f"/close/{thread}/decide", json={"approved": _ids(started)}, headers=stranger).status_code == 404
    assert client.get(f"/close/{thread}", headers=_auth("carol")).json()["status"] == "awaiting_approval"


def test_deciding_twice_is_409(client):
    started = _start(client)
    url = f"/close/{started['thread_id']}/decide"
    assert client.post(url, json={"approved": _ids(started)}, headers=_auth("carol")).status_code == 200
    assert client.post(url, json={"approved": []}, headers=_auth("carol")).status_code == 409


@pytest.mark.parametrize(
    "body",
    [
        {"entity": "acme-us", "period": "2026-13"},
        {"entity": "acme-us", "period": "Nov"},
        {"entity": "", "period": "2026-11"},
    ],
)
def test_malformed_run_is_422(client, body):
    assert client.post("/close", json=body, headers=_auth("alice")).status_code == 422


def test_the_body_cannot_name_an_approver(client):
    started = _start(client)
    url = f"/close/{started['thread_id']}/decide"
    r = client.post(url, json={"approved": _ids(started), "approver": "carol"}, headers=_auth("alice"))
    assert r.status_code == 422
    # the token's principal decides: alice (an analyst) is refused by policy, whatever a body might claim
    r = client.post(url, json={"approved": _ids(started)}, headers=_auth("alice"))
    assert r.status_code == 403 and r.json()["detail"]["code"] == "not_permitted_to_decide"


def test_decide_limits_and_auth(client):
    assert client.post("/close", json=BODY).status_code == 401
    bad = [{"rejected": {"je_1": ""}}, {"rejected": {"je_1": "x" * 501}}, {"approved": ["je"] * 101}]
    for b in bad:
        assert client.post("/close/close-x/decide", json=b, headers=_auth("carol")).status_code == 422
    assert client.post("/close/close-x/decide", json={}, headers=_auth("carol")).status_code == 409


def test_the_api_lifespan_starts_and_stops_the_close_checkpointer(monkeypatch):
    calls: list[str] = []

    async def record(name: str) -> None:
        calls.append(name)

    monkeypatch.setattr(db, "pool", _noop)
    monkeypatch.setattr(db, "close_pool", _noop)
    monkeypatch.setattr(api.filing_wiring, "startup", _noop)  # the filing chat's saver is not under test here
    monkeypatch.setattr(api.filing_wiring, "shutdown", _noop)
    monkeypatch.setattr(wiring, "startup", lambda: record("close.startup"))
    monkeypatch.setattr(wiring, "shutdown", lambda: record("close.shutdown"))
    with TestClient(api.app):
        assert calls == ["close.startup"]
    assert calls == ["close.startup", "close.shutdown"]


# ---------- the months a caller may close (close/demo_data.py) ----------
def test_periods_lists_each_entity_its_months_and_their_state_for_acme(client):
    from finance_agents.close import demo_labs, demo_months, demo_retail

    def months(catalogue, labels):
        return [
            {
                "period": p,
                "label": label,
                "source": "demo",
                "note": catalogue[p].note,
                "state": "not_started",
                "thread_id": None,
                "prepared_by": None,
                "decided_by": None,
            }
            for p, label in labels
        ]

    r = client.get("/close/periods", headers=_auth("alice"))
    assert r.status_code == 200
    assert r.json() == {
        "entities": [
            {
                "entity": "acme-us",
                "name": "Acme US",
                "periods": months(
                    demo_months.CATALOGUE,
                    (
                        ("2026-05", "May 2026"),
                        ("2026-06", "June 2026"),
                        ("2026-07", "July 2026"),
                        ("2026-08", "August 2026"),
                        ("2026-09", "September 2026"),
                        ("2026-10", "October 2026"),
                        ("2026-11", "November 2026"),
                        ("2026-12", "December 2026"),
                    ),
                ),
            },
            {
                "entity": "acme-retail",
                "name": "Acme Retail",
                "periods": months(
                    demo_retail.CATALOGUE,
                    (
                        ("2026-07", "July 2026"),
                        ("2026-08", "August 2026"),
                        ("2026-09", "September 2026"),
                        ("2026-10", "October 2026"),
                        ("2026-11", "November 2026"),
                    ),
                ),
            },
            {
                "entity": "acme-labs",
                "name": "Acme Labs",
                "periods": months(
                    demo_labs.CATALOGUE,
                    (
                        ("2026-09", "September 2026"),
                        ("2026-10", "October 2026"),
                        ("2026-11", "November 2026"),
                        ("2026-12", "December 2026"),
                    ),
                ),
            },
        ],
        "generate": {"from": "2025-01", "to": "2027-12"},
    }


def test_periods_shows_a_close_to_its_organization_and_never_to_another(client):
    started = _start(client)
    thread = started["thread_id"]
    nov = next(
        p
        for e in client.get("/close/periods", headers=_auth("bob")).json()["entities"]
        for p in e["periods"]
        if e["entity"] == "acme-us" and p["period"] == "2026-11"
    )
    assert (nov["state"], nov["thread_id"], nov["prepared_by"], nov["decided_by"]) == (
        "awaiting_approval",
        thread,
        "alice",
        None,
    )
    other = client.get("/close/periods", headers=_auth("carol", "globex"))
    assert other.json() == {"entities": [], "generate": None} and thread not in other.text


def test_periods_for_another_organization_is_empty_and_needs_a_token(client):
    r = client.get("/close/periods", headers=_auth("carol", "globex"))
    assert r.status_code == 200 and r.json() == {"entities": [], "generate": None}
    assert client.get("/close/periods").status_code == 401


@pytest.mark.parametrize(
    "period,kind,entries", [("2026-09", "demo", 1), ("2025-03", "generated", None), ("2026-08", "demo", 0)]
)
def test_a_catalogue_or_generated_month_runs_and_closes_over_the_api(client, period, kind, entries):
    from finance_agents.close import generated_months

    r = client.post("/close", json={"entity": "acme-us", "period": period}, headers=_auth("alice"))
    started = r.json()
    assert r.status_code == 200 and started["status"] == "awaiting_approval"
    source = started["package"]["books_source"]
    assert source["kind"] == kind and source["note"]
    if kind == "generated":
        assert source["seed"] == generated_months.seed_for("acme", "acme-us", period)
    else:
        assert source["seed"] is None and len(_ids(started)) == entries
    url = f"/close/{started['thread_id']}/decide"
    done = client.post(url, json={"approved": _ids(started)}, headers=_auth("carol")).json()
    assert done["status"] == "closed" and done["report"]["books_source"] == source


@pytest.mark.parametrize(
    "user,org,period", [("alice", "acme", "2024-12"), ("alice", "acme", "2028-01"), ("carol", "globex", "2026-09")]
)
def test_books_out_of_range_or_another_organizations_fail_as_before(client, user, org, period):
    r = client.post("/close", json={"entity": "acme-us", "period": period}, headers=_auth(user, org))
    out = r.json()
    assert r.status_code == 200 and out["status"] == "failed"
    assert out["report"]["reason"] == (
        "bank_reconciliation: books_not_found; flux_analysis: books_not_found; subledger_tieout: books_not_found"
    )
    assert "books_source" not in out["report"]
    other = client.post("/close", json={"entity": "acme-uk", "period": "2026-09"}, headers=_auth("alice")).json()
    assert other["status"] == "failed" and "books_not_found" in other["report"]["reason"]
