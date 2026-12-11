"""Local token semantics: the dev-token JWT to Principal, expiry, the optional audience, and group-lookup failure."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

import time
from uuid import UUID

import fakeredis.aioredis
import pytest
from finance_agents.authz.group_cache import GroupCache
from finance_agents.harness import devtoken, identity
from identity_helpers import ORG, SENTINEL, local_mode, local_token, org_resolver, verify


async def test_local_dev_token_verifies(local_mode):
    p = await verify(devtoken.mint("alice"))
    assert (p.user_id, p.org_id, p.org_slug) == ("alice", ORG, "acme")
    assert p.groups == ["finance", "analysts"] and p.roles == ["analyst"]
    assert p.token_issued_at is not None


async def test_local_missing_exp_rejected(local_mode):
    with pytest.raises(identity.InvalidToken):
        await verify(local_token())


def test_local_audience_is_required_only_when_asked_for(local_mode):
    aud = "http://localhost:8765/mcp"
    assert identity.decode_claims(local_token(exp=int(time.time()) + 60, aud=[aud, "x"]), aud)["sub"] == "alice"
    for token, wanted in [
        (local_token(exp=int(time.time()) + 60), aud),  # no aud although one is required
        (local_token(exp=int(time.time()) + 60, aud="http://other"), aud),  # another server's token
        (local_token(exp=int(time.time()) + 60, aud=aud), None),  # an aud nobody asked for stays refused
    ]:
        with pytest.raises(identity.InvalidToken):
            identity.decode_claims(token, wanted)


async def test_local_expired_rejected(local_mode):
    with pytest.raises(identity.InvalidToken):
        await verify(local_token(exp=int(time.time()) - 5))


async def test_group_resolution_failure_detail_is_logged_not_raised(local_mode, caplog):
    async def down(org_id: UUID, user_id: str) -> dict[str, list[str]]:
        raise ConnectionError(SENTINEL)

    cache = GroupCache(fakeredis.aioredis.FakeRedis(), resolver=down)
    with caplog.at_level("ERROR"), pytest.raises(identity.InvalidToken) as raised:
        await identity.verify_token(local_token(exp=int(time.time()) + 300), org_resolver=org_resolver, groups=cache)
    assert SENTINEL not in str(raised.value) and SENTINEL in caplog.text
