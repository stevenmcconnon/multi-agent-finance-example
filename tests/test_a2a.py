"""A2A endpoint: public agent card, bearer-token gate, per-skill scopes, and the close behind it. Offline: a fake
principal resolver, the in-memory ledger and checkpointer, an in-process client."""

from __future__ import annotations

from uuid import UUID

import httpx
import pytest
from finance_agents.a2a.app import build_app, resource
from finance_agents.close import wiring
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry, demo_source
from finance_agents.config import settings
from finance_agents.contracts import Principal
from finance_agents.gateway import FakeGateway
from finance_agents.harness.devtoken import mint
from finance_agents.harness.identity import InvalidToken
from langgraph.checkpoint.memory import MemorySaver

ORG, OTHER_ORG = UUID("00000000-0000-0000-0000-000000000001"), UUID("00000000-0000-0000-0000-000000000002")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance"], roles=["analyst"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
BOB = Principal(user_id="bob", org_id=ORG, org_slug="acme", groups=["engineering"], roles=["viewer"])
STRANGER = Principal(user_id="carol", org_id=OTHER_ORG, org_slug="globex", groups=[], roles=["admin"])
PEOPLE = {("alice", "acme"): ALICE, ("bob", "acme"): BOB, ("carol", "acme"): CAROL, ("carol", "globex"): STRANGER}
ALL = "close:read close:run close:approve"
RUN = {"skill": "close.run", "entity": "acme-us", "period": "2026-11"}


async def _resolve(access):
    return PEOPLE[(access.subject, access.claims["org"])]


@pytest.fixture(autouse=True)
def close_graph():
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(ledger=MemoryLedger()),
        checkpointer=MemorySaver(),
        books=demo_source,
    )
    yield
    wiring.configure()


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=build_app(resolve=_resolve))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def token(user="alice", scope=ALL, org="acme", audience=None):
    return mint(user, org=org, audience=audience or resource(), scope=scope)


async def rpc(client, tok, method, params, rid=1):
    headers = {"Authorization": f"Bearer {tok}"} if tok else {}
    return await client.post(
        "/a2a/rpc", headers=headers, json={"jsonrpc": "2.0", "id": rid, "method": method, "params": params}
    )


def message(data):
    return {
        "message": {"kind": "message", "role": "user", "messageId": "m1", "parts": [{"kind": "data", "data": data}]}
    }


async def start(client, user="alice"):
    body = (await rpc(client, token(user), "message/send", message(RUN))).json()
    return body["result"]


async def test_agent_card_is_public_and_names_skills_and_scopes(client):
    card = (await client.get("/.well-known/agent-card.json")).json()
    assert {s["id"]: s["security"] for s in card["skills"]} == {
        "close.run": [{"oauth2": ["close:run"]}],
        "close.approve": [{"oauth2": ["close:approve"]}],
    }
    assert set(card["securitySchemes"]["oauth2"]["flows"]["authorizationCode"]["scopes"]) == set(ALL.split())


async def test_no_token_and_wrong_audience_are_401(client):
    assert (await rpc(client, None, "tasks/get", {"id": "x"})).status_code == 401
    mcp_token = token(audience=settings.hr_mcp_resource)  # minted for the MCP server, not this one
    assert (await rpc(client, mcp_token, "tasks/get", {"id": "x"})).status_code == 401


async def test_read_only_scope_cannot_run_and_the_challenge_names_the_scope(client):
    r = await rpc(client, token(scope="close:read"), "message/send", message(RUN))
    assert (
        r.status_code == 403 and r.headers["www-authenticate"] == 'Bearer error="insufficient_scope", scope="close:run"'
    )
    assert r.json()["error"]["message"] == "insufficient_scope: close:run"


async def test_run_waits_for_approval_with_the_package(client):
    task = await start(client)
    assert task["status"]["state"] == "input-required" and task["id"] == task["contextId"]
    [artifact] = task["artifacts"]
    assert len(artifact["parts"][0]["data"]["entries"]) == 3
    got = (await rpc(client, token(scope="close:read"), "tasks/get", {"id": task["id"]})).json()["result"]
    assert got["status"]["state"] == "input-required"


async def test_a_different_approver_completes_the_close(client):
    task = await start(client)
    ids = [e["id"] for e in task["artifacts"][0]["parts"][0]["data"]["entries"]]
    approve = {"skill": "close.approve", "taskId": task["id"], "approved": ids}
    done = (await rpc(client, token("carol"), "message/send", message(approve))).json()["result"]
    assert done["status"]["state"] == "completed"
    assert done["artifacts"][0]["parts"][0]["data"]["trial_balance_sums_to_zero"] is True


async def test_preparer_approving_their_own_entries_is_refused_and_the_task_still_waits(client):
    task = await start(client, user="carol")
    ids = [e["id"] for e in task["artifacts"][0]["parts"][0]["data"]["entries"]]
    approve = {"skill": "close.approve", "taskId": task["id"], "approved": ids}
    r = await rpc(client, token("carol"), "message/send", message(approve))
    assert r.status_code == 403 and r.json()["error"]["code"] == -32010
    assert r.json()["error"]["message"].startswith("preparer_cannot_decide:")
    got = (await rpc(client, token(scope="close:read"), "tasks/get", {"id": task["id"]})).json()["result"]
    assert got["status"]["state"] == "input-required"


async def test_a_viewer_who_rejects_everything_is_refused_and_a_controller_still_completes(client):
    task = await start(client)
    ids = [e["id"] for e in task["artifacts"][0]["parts"][0]["data"]["entries"]]
    reject = {"skill": "close.approve", "taskId": task["id"], "rejected": {i: "no" for i in ids}}
    r = await rpc(client, token("bob"), "message/send", message(reject))
    assert r.status_code == 403 and r.json()["error"]["message"].startswith("not_permitted_to_decide:")
    approve = {"skill": "close.approve", "taskId": task["id"], "approved": ids}
    done = (await rpc(client, token("carol"), "message/send", message(approve))).json()["result"]
    assert done["status"]["state"] == "completed"


async def test_a_contradictory_decision_is_invalid_params_and_the_task_still_waits(client):
    task = await start(client)
    ids = [e["id"] for e in task["artifacts"][0]["parts"][0]["data"]["entries"]]
    both = {"skill": "close.approve", "taskId": task["id"], "approved": ids, "rejected": {ids[0]: "no"}}
    r = (await rpc(client, token("carol"), "message/send", message(both))).json()
    assert r["error"]["code"] == -32602 and r["error"]["message"].startswith("invalid_decision:")
    got = (await rpc(client, token(scope="close:read"), "tasks/get", {"id": task["id"]})).json()["result"]
    assert got["status"]["state"] == "input-required"


async def test_a_partial_decision_is_invalid_params_and_the_task_can_still_be_completed(client):
    task = await start(client)
    ids = [e["id"] for e in task["artifacts"][0]["parts"][0]["data"]["entries"]]
    partial = {"skill": "close.approve", "taskId": task["id"], "approved": ids[:1]}
    r = (await rpc(client, token("carol"), "message/send", message(partial))).json()
    assert r["error"]["code"] == -32602 and r["error"]["message"].startswith("invalid_decision:")
    got = (await rpc(client, token(scope="close:read"), "tasks/get", {"id": task["id"]})).json()["result"]
    assert got["status"]["state"] == "input-required"
    whole = {"skill": "close.approve", "taskId": task["id"], "approved": ids}
    done = (await rpc(client, token("carol"), "message/send", message(whole))).json()["result"]
    assert done["status"]["state"] == "completed"


async def test_another_organization_cannot_read_or_approve_a_task(client):
    task = await start(client)
    other = token("carol", org="globex")
    got = (await rpc(client, other, "tasks/get", {"id": task["id"]})).json()
    assert got["error"]["code"] == -32001
    approve = {"skill": "close.approve", "taskId": task["id"], "approved": []}
    assert (await rpc(client, other, "message/send", message(approve))).json()["error"]["code"] == -32001


async def test_malformed_requests_are_json_rpc_errors(client):
    assert (await rpc(client, token(), "tasks/cancel", {})).json()["error"]["code"] == -32601
    assert (await rpc(client, token(), "message/send", message({"skill": "close.run"}))).json()["error"][
        "code"
    ] == -32602
    assert (await rpc(client, token(), "message/send", message({"skill": "nope"}))).json()["error"]["code"] == -32602


async def test_a_task_that_already_closed_cannot_be_approved_again(client):
    task = await start(client)
    ids = [e["id"] for e in task["artifacts"][0]["parts"][0]["data"]["entries"]]
    approve = {"skill": "close.approve", "taskId": task["id"], "approved": ids}
    assert (await rpc(client, token("carol"), "message/send", message(approve))).json()["result"]["status"][
        "state"
    ] == "completed"
    again = (await rpc(client, token("carol"), "message/send", message(approve))).json()
    assert again["error"]["code"] == -32004 and "nothing is pending" in again["error"]["message"]


async def test_a_message_that_is_not_an_object_is_invalid_params(client):
    r = await rpc(client, token(), "message/send", {"message": [1]})
    assert r.status_code == 200 and r.json()["error"]["code"] == -32602


async def test_a_signed_token_for_an_unknown_organization_is_401(close_graph):
    async def unknown_org(access):
        raise InvalidToken("unknown org")

    transport = httpx.ASGITransport(app=build_app(resolve=unknown_org))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await rpc(c, token(org="nowhere"), "message/send", message(RUN))
    assert r.status_code == 401 and r.headers["www-authenticate"] == 'Bearer error="invalid_token"'


async def test_the_401_challenge_names_an_error_only_when_a_token_was_presented(client):
    assert (await rpc(client, None, "tasks/get", {"id": "x"})).headers["www-authenticate"] == "Bearer"
    assert (await rpc(client, "junk", "tasks/get", {"id": "x"})).headers["www-authenticate"] == (
        'Bearer error="invalid_token"'
    )
