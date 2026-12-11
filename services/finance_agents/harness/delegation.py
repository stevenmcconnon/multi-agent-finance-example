"""Delegated tokens for agent-to-service calls: Open Authorization (OAuth) 2.0 Token Exchange (Request for Comments
(RFC) 8693) in miniature.

An agent never forwards the user's own token to a downstream service (the "token passthrough" the Model
Context Protocol (MCP) authorization rules forbid). It asks for a new one that is:

  audience-bound   `aud` is the one service it is for (RFC 8707 resource indicator); any other service refuses it
  down-scoped      only the scopes this call needs, and never more than the person's roles allow
  short-lived      five minutes
  attributed       `sub` is still the person; `act.sub` names the agent acting for them, so the downstream
                   audit trail records both

In production: the harness posts to the authorization server's token endpoint with
    grant_type=urn:ietf:params:oauth:grant-type:token-exchange, the user's access token as subject_token and
    the agent's workload credential as actor_token; the server applies its own policy and signs with its key.
In this demo: `exchange` mints the token from the already-verified Principal with the local signing secret,
    because the local issuer is a function, not a server.
"""

from __future__ import annotations

import time
import uuid

from jose import jwt

from ..config import settings
from ..contracts import Principal
from .identity import LOCAL_ISSUER

TTL_SECONDS = 300
# What each role may ever be granted for a downstream service (the ledger). The `close:*` scopes gate the MCP and
# A2A doors and come from the caller's token, never from this table. Roles come from the database (authz.group_cache).
ROLE_SCOPES: dict[str, set[str]] = {
    "viewer": {"ledger:read"},
    "analyst": {"ledger:read", "ledger:draft"},
    "admin": {"ledger:read", "ledger:draft", "ledger:post"},
}


class ScopeDenied(Exception):
    """None of the requested scopes is permitted for this principal's roles."""


def permitted_scopes(principal: Principal) -> set[str]:
    return set().union(*(ROLE_SCOPES.get(role, set()) for role in principal.roles))


def exchange(principal: Principal, *, actor: str, audience: str, scopes: list[str]) -> str:
    """A token for `actor` to call `audience` for `principal`, carrying the requested scopes they may hold.
    Every requested scope must be permitted: a partial grant would fail later, at the service, with less context."""
    denied = set(scopes) - permitted_scopes(principal)
    if denied or not scopes:
        raise ScopeDenied(f"{principal.user_id} may not be granted {sorted(denied) or 'an empty scope'}")
    now = int(time.time())
    claims = {
        "iss": LOCAL_ISSUER,
        "sub": principal.user_id,
        "org": principal.org_slug,
        "aud": audience,
        "scope": " ".join(sorted(scopes)),
        "act": {"sub": actor},
        "iat": now,
        "exp": now + TTL_SECONDS,
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(claims, settings.hr_jwt_secret, algorithm="HS256")
