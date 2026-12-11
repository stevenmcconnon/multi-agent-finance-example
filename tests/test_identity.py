"""Offline: JWT -> Principal in local and Cognito mode, the AWS boot guard (audit findings 1 and 9) and the signing-key
cache. No DB: the org resolver and the group resolver are stubbed; the JWKS fetch is a stubbed httpx transport."""

from __future__ import annotations

import time
import uuid
from uuid import UUID

import fakeredis.aioredis
import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from finance_agents.authz.group_cache import GroupCache
from finance_agents.harness import devtoken, identity
from jose import jwk, jwt

ORG = UUID("00000000-0000-0000-0000-000000000001")
POOL, REGION, CLIENT = "us-east-1_TEST", "us-east-1", "test-client-id"
ISSUER = f"https://cognito-idp.{REGION}.amazonaws.com/{POOL}"

_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PRIVATE_PEM = _key.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
).decode()
PUBLIC_PEM = (
    _key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
)
JWKS = {"keys": [{**jwk.construct(PUBLIC_PEM, algorithm="RS256").to_dict(), "kid": "test-kid"}]}
SCOPE = identity.REQUIRED_SCOPE


async def org_resolver(slug: str) -> UUID:
    if slug != "acme":
        raise identity.InvalidToken(f"unknown org {slug!r}")
    return ORG


async def resolve_stub(org_id: UUID, user_id: str) -> dict[str, list[str]]:
    return (
        {"groups": ["finance", "analysts"], "roles": ["analyst"]} if user_id == "alice" else {"groups": [], "roles": []}
    )


def groups() -> GroupCache:
    return GroupCache(fakeredis.aioredis.FakeRedis(), resolver=resolve_stub)


async def verify(token: str):
    return await identity.verify_token(token, org_resolver=org_resolver, groups=groups())


def local_token(**claims) -> str:
    base = {"sub": "alice", "org": "acme", "iss": identity.LOCAL_ISSUER, "iat": int(time.time())}
    return jwt.encode({**base, **claims}, identity.settings.hr_jwt_secret, algorithm="HS256")


def cognito_token(**overrides) -> str:
    now = int(time.time())
    claims = {
        "sub": str(uuid.uuid4()),
        "username": "alice",  # an access token names the user `username`; `cognito:username` is an ID-token claim
        "cognito:groups": ["org:acme", "finance", "analysts", "role:analyst"],
        "iss": ISSUER,
        "client_id": CLIENT,  # access tokens carry `client_id`, never `aud`
        "scope": f"openid {SCOPE}",
        "token_use": "access",
        "iat": now,
        "exp": now + 600,
        **overrides,
    }
    return jwt.encode(claims, PRIVATE_PEM, algorithm="RS256", headers={"kid": "test-kid"})


def _serve(doc: dict, calls: list | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request.url)
        return httpx.Response(200, json=doc)

    return httpx.MockTransport(handler)


@pytest.fixture
def local_mode(monkeypatch):
    monkeypatch.setattr(identity.settings, "hr_jwt_mode", "local")


@pytest.fixture
def cognito_mode(monkeypatch):
    monkeypatch.setattr(identity.settings, "hr_jwt_mode", "cognito")
    monkeypatch.setattr(identity.settings, "cognito_user_pool_id", POOL)
    monkeypatch.setattr(identity.settings, "cognito_region", REGION)
    monkeypatch.setattr(identity.settings, "cognito_app_client_id", CLIENT)
    monkeypatch.setattr(
        identity, "_jwks_client", identity.JwksClient("https://keys.test/jwks.json", transport=_serve(JWKS))
    )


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


async def test_cognito_token_maps_username_and_org_group(cognito_mode):
    p = await verify(cognito_token())
    assert (p.user_id, p.org_id, p.org_slug) == ("alice", ORG, "acme")
    assert p.groups == ["finance", "analysts"] and p.roles == ["analyst"]  # from the resolver, not the token


async def test_cognito_token_groups_are_only_a_hint(cognito_mode):
    p = await verify(cognito_token(**{"username": "bob", "cognito:groups": ["org:acme", "role:admin"]}))
    assert p.roles == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"cognito:groups": ["finance"]},  # no org: group
        {"cognito:groups": ["org:acme", "org:other"]},  # two org: groups
        {"client_id": "someone-else"},
        {"scope": "openid email"},  # the API scope is missing
        {"scope": None},
        {"client_id": None},
        {"iss": "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_OTHER"},
        {"token_use": "id"},  # an ID token authenticates a client session, it is not the API credential
        {"username": None},
        {"exp": int(time.time()) - 5},
        {"username": ""},
    ],
)
async def test_cognito_token_rejected(cognito_mode, overrides):
    with pytest.raises(identity.InvalidToken):
        await verify(cognito_token(**overrides))


async def test_cognito_missing_exp_rejected(cognito_mode):
    now = int(time.time())
    claims = {"sub": "x", "username": "alice", "cognito:groups": ["org:acme"], "iss": ISSUER, "client_id": CLIENT}
    claims |= {"token_use": "access", "scope": SCOPE, "iat": now}
    with pytest.raises(identity.InvalidToken):
        await verify(jwt.encode(claims, PRIVATE_PEM, algorithm="RS256", headers={"kid": "test-kid"}))


async def test_cognito_wrong_key_rejected(cognito_mode):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = other.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    now = int(time.time())
    claims = {"username": "alice", "cognito:groups": ["org:acme"], "iss": ISSUER, "client_id": CLIENT}
    claims |= {"token_use": "access", "scope": SCOPE, "exp": now + 600}
    with pytest.raises(identity.InvalidToken):
        await verify(jwt.encode(claims, pem, algorithm="RS256", headers={"kid": "test-kid"}))


def test_check_config_refuses_aws_with_local_jwt(monkeypatch):
    monkeypatch.setattr(identity.settings, "hr_mode", "aws")
    monkeypatch.setattr(identity.settings, "hr_jwt_mode", "local")
    monkeypatch.setattr(identity.settings, "hr_jwt_secret", "a-real-secret")
    with pytest.raises(RuntimeError):
        identity.check_config()


def test_check_config_refuses_aws_with_default_secret(monkeypatch):
    monkeypatch.setattr(identity.settings, "hr_mode", "aws")
    monkeypatch.setattr(identity.settings, "hr_jwt_mode", "cognito")
    monkeypatch.setattr(identity.settings, "hr_jwt_secret", "dev-only-change-me")
    with pytest.raises(RuntimeError):
        identity.check_config()


def test_check_config_allows_local_defaults_and_proper_aws(monkeypatch):
    monkeypatch.setattr(identity.settings, "hr_mode", "local")
    identity.check_config()
    monkeypatch.setattr(identity.settings, "hr_mode", "aws")
    monkeypatch.setattr(identity.settings, "hr_jwt_mode", "cognito")
    monkeypatch.setattr(identity.settings, "hr_jwt_secret", "a-real-secret")
    identity.check_config()


async def test_cognito_rejects_none_algorithm(cognito_mode):
    unsigned = jwt.encode({"username": "alice"}, "", algorithm="HS256")
    with pytest.raises(identity.InvalidToken):
        await verify(unsigned)


# --- signing-key cache: TTL, one refetch on an unknown key id, rate limit ------------------------------------------


def _rotated() -> tuple[dict, str]:
    """A second key pair published under another kid, and a token signed by it."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    pub = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    doc = {"keys": [{**jwk.construct(pub.decode(), algorithm="RS256").to_dict(), "kid": "new-kid"}]}
    now = int(time.time())
    claims = {"username": "alice", "cognito:groups": ["org:acme"], "iss": ISSUER, "client_id": CLIENT}
    claims |= {"token_use": "access", "scope": SCOPE, "exp": now + 600}
    return doc, jwt.encode(claims, pem, algorithm="RS256", headers={"kid": "new-kid"})


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_jwks_rotation_is_picked_up_without_restart(monkeypatch, cognito_mode):
    new_doc, new_token = _rotated()
    served, calls, clock = [JWKS], [], Clock()

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, json=served[0])

    client = identity.JwksClient("https://keys.test/jwks.json", transport=httpx.MockTransport(handler), clock=clock)
    monkeypatch.setattr(identity, "_jwks_client", client)
    await verify(cognito_token())
    served[0] = {"keys": JWKS["keys"] + new_doc["keys"]}  # Cognito rotates: the new kid appears
    clock.now += 31  # past the refetch rate limit, well inside the TTL
    assert (await verify(new_token)).user_id == "alice"
    assert len(calls) == 2


async def test_jwks_unknown_kid_refetches_once_then_rate_limits(monkeypatch, cognito_mode):
    calls, clock = [], Clock()
    client = identity.JwksClient("https://keys.test/jwks.json", transport=_serve(JWKS, calls), clock=clock)
    monkeypatch.setattr(identity, "_jwks_client", client)
    await verify(cognito_token())
    bad = jwt.encode({"username": "x"}, PRIVATE_PEM, algorithm="RS256", headers={"kid": "ghost"})
    clock.now += 31
    for _ in range(5):  # a flood of bad tokens costs one fetch, not five
        with pytest.raises(identity.InvalidToken):
            await verify(bad)
    assert len(calls) == 2


async def test_jwks_ttl_expiry_refetches(monkeypatch, cognito_mode):
    calls, clock = [], Clock()
    client = identity.JwksClient("https://keys.test/jwks.json", ttl=100, transport=_serve(JWKS, calls), clock=clock)
    monkeypatch.setattr(identity, "_jwks_client", client)
    await verify(cognito_token())
    await verify(cognito_token())
    assert len(calls) == 1  # cached
    clock.now += 101
    await verify(cognito_token())
    assert len(calls) == 2


async def test_jwks_endpoint_down_is_a_401_not_a_crash(monkeypatch, cognito_mode):
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    client = identity.JwksClient("https://keys.test/jwks.json", transport=httpx.MockTransport(boom), clock=Clock())
    monkeypatch.setattr(identity, "_jwks_client", client)
    with pytest.raises(identity.InvalidToken):
        await verify(cognito_token())


SENTINEL = "SENTINEL-db.internal:5432"


async def test_jwks_failure_detail_is_logged_not_raised(monkeypatch, cognito_mode, caplog):
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(SENTINEL)

    monkeypatch.setattr(
        identity,
        "_jwks_client",
        identity.JwksClient("https://keys.test/jwks.json", transport=httpx.MockTransport(boom)),
    )
    with caplog.at_level("ERROR"), pytest.raises(identity.InvalidToken) as raised:
        await verify(cognito_token())
    assert SENTINEL not in str(raised.value) and SENTINEL in caplog.text


async def test_group_resolution_failure_detail_is_logged_not_raised(local_mode, caplog):
    async def down(org_id: UUID, user_id: str) -> dict[str, list[str]]:
        raise ConnectionError(SENTINEL)

    cache = GroupCache(fakeredis.aioredis.FakeRedis(), resolver=down)
    with caplog.at_level("ERROR"), pytest.raises(identity.InvalidToken) as raised:
        await identity.verify_token(local_token(exp=int(time.time()) + 300), org_resolver=org_resolver, groups=cache)
    assert SENTINEL not in str(raised.value) and SENTINEL in caplog.text
