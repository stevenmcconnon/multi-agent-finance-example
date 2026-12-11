"""MCP over HTTP as an OAuth resource server: discovery, audience binding, scopes, and the harness gate still holding.
No database and no network: a fake principal resolver and an in-process Starlette test client."""

from __future__ import annotations

import json
import time
from uuid import UUID

import fakeredis.aioredis
import pytest
from finance_agents.authz.group_cache import GroupCache
from finance_agents.config import settings
from finance_agents.contracts import Principal
from finance_agents.harness import identity
from finance_agents.harness.devtoken import mint
from finance_agents.harness.registry import ToolRegistry
from finance_agents.harness.tools import CalculatorTool, CreateTicketTool
from finance_agents.mcp_server.http import AudienceVerifier, build_app, resolve_principal
from jose import jwt
from starlette.testclient import TestClient

ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance"], roles=["analyst"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
RESOURCE = settings.hr_mcp_resource
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
PEOPLE = {"alice": ALICE, "carol": CAROL}


async def _resolve(access):
    return PEOPLE[access.subject]


@pytest.fixture
def client():
    app = build_app(ToolRegistry([CalculatorTool(), CreateTicketTool()]), resolve=_resolve)
    with TestClient(app, base_url=RESOURCE) as c:  # host must be localhost: the SDK's DNS-rebinding guard is on
        yield c


def _rpc(client, token, method, params=None, id=1):
    headers = {**HEADERS, "Authorization": f"Bearer {token}"} if token else HEADERS
    body = {"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}
    return client.post("/mcp", headers=headers, content=json.dumps(body))


def _call(client, token, tool, arguments):
    r = _rpc(client, token, "tools/call", {"name": tool, "arguments": arguments})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["structuredContent"], "a tool that advertises an output schema must return structured content"
    return result["structuredContent"]


def test_metadata_names_resource_issuer_and_scopes(client):
    body = client.get("/.well-known/oauth-protected-resource").json()
    assert body["resource"].rstrip("/") == RESOURCE
    assert body["authorization_servers"] and body["scopes_supported"] == ["close:read"]


def test_no_token_is_401_with_discovery_pointer(client):
    r = _rpc(client, None, "tools/list")
    assert r.status_code == 401 and "resource_metadata=" in r.headers["www-authenticate"]


def test_bad_signature_and_expired_are_401(client):
    forged = jwt.encode(
        {
            "iss": "multi-agent-finance-example-local",
            "sub": "alice",
            "org": "acme",
            "aud": RESOURCE,
            "scope": "close:read",
            "exp": int(time.time()) + 60,
        },
        "wrong-secret",
        algorithm="HS256",
    )
    expired = mint("alice", ttl_seconds=-10, audience=RESOURCE, scope="close:read")
    assert _rpc(client, forged, "tools/list").status_code == 401
    assert _rpc(client, expired, "tools/list").status_code == 401


def test_token_for_another_audience_or_none_is_401(client):
    ledger = mint("alice", audience=settings.hr_ledger_resource, scope="close:read")
    assert _rpc(client, ledger, "tools/list").status_code == 401
    assert _rpc(client, mint("alice", scope="close:read"), "tools/list").status_code == 401  # no aud


def test_right_audience_without_close_read_is_403(client):
    token = mint("alice", audience=RESOURCE, scope="ledger:read")
    assert _rpc(client, token, "tools/list").status_code == 403


def test_valid_token_initialize_list_and_call(client):
    token = mint("alice", audience=RESOURCE, scope="close:read")
    init = _rpc(
        client,
        token,
        "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}},
    )
    assert init.status_code == 200 and init.json()["result"]["serverInfo"]["name"]
    names = {t["name"] for t in _rpc(client, token, "tools/list", id=2).json()["result"]["tools"]}
    assert names == {"calculator", "create_ticket"}  # listed for everyone; scope and Cedar refuse at call time
    out = _call(client, token, "calculator", {"expression": "2+2*3"})
    assert out["ok"] and float(out["output"]["value"]) == 8


def test_write_tool_without_approve_scope_never_reaches_run_tool(client, offline):
    token = mint("carol", audience=RESOURCE, scope="close:read")
    out = _call(client, token, "create_ticket", {"title": "x"})
    assert out["ok"] is False and out["error"] == "insufficient_scope: close:approve"
    assert offline == []  # run_tool audits every call it handles


def test_write_tool_with_approve_scope_still_needs_approval(client):
    token = mint("carol", audience=RESOURCE, scope="close:read close:approve")
    out = _call(client, token, "create_ticket", {"title": "x"})
    assert out["ok"] is False and out["error"] == "approval_required"


def _claims(**over):
    now = int(time.time())
    base = {"iss": identity.LOCAL_ISSUER, "sub": "carol", "org": "acme", "aud": RESOURCE, "scope": "close:read"}
    return {**base, "exp": now + 60, "iat": now, **over}


def _sign(claims, algorithm="HS256"):
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, settings.hr_jwt_secret, algorithm=algorithm)


async def test_a_list_valued_audience_that_names_this_server_is_accepted():
    token = _sign(_claims(aud=[RESOURCE, "http://elsewhere"]))
    access = await AudienceVerifier().verify_token(token)
    assert access is not None and access.resource == RESOURCE


@pytest.mark.parametrize(
    "token",
    [
        _sign(_claims(exp=None)),  # no expiry
        _sign(_claims(iss="someone-else")),
        _sign(_claims(), algorithm="HS384"),
    ],
    ids=["missing-exp", "wrong-issuer", "wrong-algorithm"],
)
def test_other_token_defects_are_401(client, token):
    assert _rpc(client, token, "tools/list").status_code == 401


async def test_cognito_mode_is_refused_until_a_key_set_check_exists(monkeypatch):
    monkeypatch.setattr(settings, "hr_jwt_mode", "cognito")
    assert await AudienceVerifier().verify_token(_sign(_claims())) is None


@pytest.fixture
def directory(monkeypatch):
    async def fetch(sql, params=()):
        return [{"id": ORG}]

    async def resolver(org_id, user_id):
        return {"groups": [], "roles": ["viewer"]}  # the database says viewer, whatever the token claims

    monkeypatch.setattr("finance_agents.db.fetch", fetch)
    monkeypatch.setattr(identity, "_group_cache", GroupCache(fakeredis.aioredis.FakeRedis(), resolver=resolver))


async def test_roles_come_from_the_database_not_the_token(directory):
    access = await AudienceVerifier().verify_token(_sign(_claims(roles=["admin"])))
    assert access is not None
    assert (await resolve_principal(access)).roles == ["viewer"]


async def test_a_token_without_an_org_claim_never_reaches_the_database(directory):
    access = await AudienceVerifier().verify_token(_sign(_claims(org=None)))
    assert access is not None
    with pytest.raises(identity.InvalidToken):
        await resolve_principal(access)
