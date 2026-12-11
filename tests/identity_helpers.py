"""Shared offline wiring for the identity tests: the keys, token builders, resolver stubs and the mode fixtures.

No DB: the org resolver and the group resolver are stubbed; the JWKS fetch is a stubbed httpx transport."""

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
from finance_agents.harness import identity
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


SENTINEL = "SENTINEL-db.internal:5432"


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now
