"""Signing-key cache: TTL, one refetch on an unknown key id, rate limit, and a failing key endpoint."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

import time

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from finance_agents.harness import identity
from identity_helpers import (
    CLIENT,
    ISSUER,
    JWKS,
    PRIVATE_PEM,
    SCOPE,
    SENTINEL,
    Clock,
    _serve,
    cognito_mode,
    cognito_token,
    verify,
)
from jose import jwk, jwt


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
