"""The close routes offline: FastAPI TestClient over the real close graph (FakeGateway, MemorySaver, MemoryLedger)."""

from __future__ import annotations

from uuid import UUID

import fakeredis
import pytest
from fastapi.testclient import TestClient
from finance_agents import db
from finance_agents.api import app as api
from finance_agents.authz.group_cache import GroupCache
from finance_agents.close import graph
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

    monkeypatch.setattr(api, "verify_token", verify)
    graph.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=demo_source, ledger=MemoryLedger()),
        checkpointer=MemorySaver(),
        books=demo_source,
    )
    with TestClient(api.app) as c:
        yield c
    graph.configure()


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


def test_the_preparer_deciding_leaves_drafts_and_the_report_says_why(client):
    started = _start(client, "carol")  # the admin prepares, then tries to approve her own entries
    r = client.post(f"/close/{started['thread_id']}/decide", json={"approved": _ids(started)}, headers=_auth("carol"))
    report = r.json()["report"]
    assert r.status_code == 200 and r.json()["status"] == "open"
    assert {p["error"] for p in report["posted"]} == {"separation_of_duties"}
    assert {e["status"] for e in report["entries"]} == {"draft"}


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
    assert {p["error"] for p in r.json()["report"]["posted"]} == {"forbidden"}


def test_decide_limits_and_auth(client):
    assert client.post("/close", json=BODY).status_code == 401
    bad = [{"rejected": {"je_1": ""}}, {"rejected": {"je_1": "x" * 501}}, {"approved": ["je"] * 101}]
    for b in bad:
        assert client.post("/close/close-x/decide", json=b, headers=_auth("carol")).status_code == 422
    assert client.post("/close/close-x/decide", json={}, headers=_auth("carol")).status_code == 409
