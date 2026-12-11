"""Who is calling: the bearer-token dependency that turns a JWT into a `Principal` (401 on any failure), and the
per-principal rate limit shared by the routes that start work.

It deliberately holds no route and no business rule; the routes (api/routes/) depend on it, never the other way round.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ..contracts import Principal
from ..guardrails.ratelimit import LIMITER
from ..harness.identity import InvalidToken, verify_token

log = logging.getLogger(__name__)
_bearer = HTTPBearer(auto_error=False)


async def current_principal(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if creds is None:
        raise HTTPException(401, "missing bearer token")
    try:
        return await verify_token(creds.credentials)
    except InvalidToken as exc:
        log.info("token refused: %s", exc)  # the reason is for the operator; the client always gets the same words
        raise HTTPException(401, "invalid token", headers={"WWW-Authenticate": "Bearer"}) from None


Caller = Annotated[Principal, Depends(current_principal)]


async def rate_limited(principal: Caller) -> None:
    wait = await LIMITER.retry_after(principal)
    if wait:
        raise HTTPException(429, "rate limit exceeded", headers={"Retry-After": str(wait)})
