"""Local dev tokens for the seeded identities. `uv run python -m finance_agents.harness.devtoken alice`.
The same `mint()` backs POST /auth/dev-token. Groups/roles in the token are a hint; the DB wins.

A token for the MCP-over-HTTP server must name its audience and scopes:
`python -m finance_agents.harness.devtoken alice --audience http://localhost:8765 --scope "close:read close:run"`"""

from __future__ import annotations

import argparse
import time

from jose import jwt

from ..config import settings
from .identity import LOCAL_ISSUER

# Mirrors db/migrations/0002_seed_dev.sql.
DEV_USERS = {
    "alice": {"groups": ["finance", "analysts"], "roles": ["analyst"]},
    "bob": {"groups": ["engineering"], "roles": ["viewer"]},
    "carol": {"groups": [], "roles": ["admin"]},
}


def mint(
    user: str,
    org: str = "acme",
    ttl_seconds: int = 8 * 3600,
    *,
    audience: str | None = None,
    scope: str | None = None,
) -> str:
    if user not in DEV_USERS:
        raise KeyError(f"unknown dev user {user!r}; one of {sorted(DEV_USERS)}")
    now = int(time.time())
    claims = {
        "sub": user,
        "org": org,
        **DEV_USERS[user],
        "iss": LOCAL_ISSUER,
        "iat": now,
        "exp": now + ttl_seconds,
    }
    if audience:
        claims["aud"] = audience
    if scope:
        claims["scope"] = scope
    return jwt.encode(claims, settings.hr_jwt_secret, algorithm="HS256")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("user", nargs="?", default="alice")
    parser.add_argument("--audience")
    parser.add_argument("--scope")
    args = parser.parse_args()
    print(mint(args.user, audience=args.audience, scope=args.scope))
