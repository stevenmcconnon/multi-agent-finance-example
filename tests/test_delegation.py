"""Token exchange: a delegated token is bound to one audience, carries only permitted scopes, names the
agent, and expires in minutes."""

from __future__ import annotations

import time
from uuid import UUID

import pytest
from finance_agents.config import settings
from finance_agents.contracts import Principal
from finance_agents.harness.delegation import TTL_SECONDS, ScopeDenied, exchange
from jose import jwt

LEDGER = "http://localhost:8090"
ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance"], roles=["analyst"])
BOB = Principal(user_id="bob", org_id=ORG, org_slug="acme", groups=["engineering"], roles=["viewer"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", roles=["admin"])


def _claims(token: str, audience: str = LEDGER) -> dict:
    return jwt.decode(token, settings.hr_jwt_secret, algorithms=["HS256"], audience=audience)


def test_token_names_the_person_the_agent_the_audience_and_the_scope():
    claims = _claims(exchange(ALICE, actor="agent:preparer", audience=LEDGER, scopes=["ledger:draft"]))
    assert claims["sub"] == "alice" and claims["org"] == "acme"
    assert claims["act"] == {"sub": "agent:preparer"}
    assert claims["aud"] == LEDGER and claims["scope"] == "ledger:draft"
    assert 0 < claims["exp"] - time.time() <= TTL_SECONDS


def test_a_token_for_one_service_is_refused_by_another():
    token = exchange(ALICE, actor="agent:preparer", audience=LEDGER, scopes=["ledger:draft"])
    with pytest.raises(Exception, match="audience"):
        _claims(token, audience="http://localhost:8765")


def test_scopes_never_exceed_the_roles():
    with pytest.raises(ScopeDenied):  # an analyst drafts; only a controller (admin) posts
        exchange(ALICE, actor="agent:preparer", audience=LEDGER, scopes=["ledger:post"])
    with pytest.raises(ScopeDenied):  # one denied scope refuses the whole request, never a partial grant
        exchange(ALICE, actor="agent:preparer", audience=LEDGER, scopes=["ledger:draft", "ledger:post"])
    with pytest.raises(ScopeDenied):
        exchange(BOB, actor="agent:preparer", audience=LEDGER, scopes=["ledger:draft"])
    with pytest.raises(ScopeDenied):
        exchange(CAROL, actor="agent:controller-desk", audience=LEDGER, scopes=[])
    assert _claims(exchange(CAROL, actor="agent:controller-desk", audience=LEDGER, scopes=["ledger:post"]))


def test_every_token_is_unique():
    a = exchange(ALICE, actor="agent:preparer", audience=LEDGER, scopes=["ledger:read"])
    b = exchange(ALICE, actor="agent:preparer", audience=LEDGER, scopes=["ledger:read"])
    assert _claims(a)["jti"] != _claims(b)["jti"]
