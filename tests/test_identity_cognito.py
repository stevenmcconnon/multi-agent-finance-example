"""Cognito claim validation: issuer, signature, client, scope, token_use, expiry, the org group and the boot guard."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from finance_agents.harness import identity
from identity_helpers import CLIENT, ISSUER, ORG, PRIVATE_PEM, SCOPE, cognito_mode, cognito_token, verify
from jose import jwt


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
