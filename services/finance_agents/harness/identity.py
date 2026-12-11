"""JSON Web Token (JWT) -> Principal. local: shared-secret (HS256) with HR_JWT_SECRET. cognito: the browser sends the
Cognito ACCESS token (the OAuth credential for a resource API; an ID token only authenticates a client session), checked
against the pool's JSON Web Key Set (JWKS: async fetch, time-to-live cache, one rate-limited refetch on an unknown key
id) for signature, algorithm, iss, exp, token_use=access, `client_id` (access tokens carry no `aud`) and the API scope.
In production: the same checks, plus a pre-token-generation trigger (V2) if org/role claims must move out of
`cognito:groups`. In this demo: the org comes from the `org:<slug>` entry of `cognito:groups`, which access tokens carry
natively, because a trigger Lambda adds a deployable for no claim the demo needs.

Who the caller IS comes from the token; what they MAY do comes from the database (authz.group_cache),
token groups are a hint only. `exp` is required in both modes. Any failure raises InvalidToken; callers
turn that into 401 with a fixed message; an infrastructure failure's detail is logged here, never raised.
Nothing here reads the prompt. Claim layout: docs/CONTRACTS.md "JWT".

What each mode checks (decode_claims, then identity_from_claims):

| Check                 | local token (HR_JWT_MODE=local)         | Cognito access token (HR_JWT_MODE=cognito)        |
|-----------------------|-----------------------------------------|---------------------------------------------------|
| issuer `iss`          | must equal LOCAL_ISSUER                 | must equal the user pool URL (region, pool id)    |
| signature, algorithm  | HS256 with the shared HR_JWT_SECRET     | RS256 against the pool's key set (JWKS, by `kid`) |
| audience `aud`        | required only when the caller names one | not checked; `client_id` must be the app client   |
| `token_use`, scope    | neither is checked                      | `token_use` is `access`; scope has `api/access`   |
| expiry `exp`          | required                                | required                                          |
| user, organization    | `sub` claim, `org` claim (slug)         | `username`, the one `org:<slug>` group            |
| groups and roles      | the database, never the token           | the database; token groups are a hint only        |
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID

import httpx
from jose import jwt

from ..authz.group_cache import GroupCache
from ..config import Settings, settings
from ..contracts import Principal

log = logging.getLogger(__name__)
LOCAL_ISSUER = "multi-agent-finance-example-local"
REQUIRED_SCOPE = "api/access"  # Terraform modules/identity: resource server `api`, scope `access`
ORG_GROUP_PREFIX = "org:"  # Cognito group `org:<slug>` names the user's org (Terraform modules/identity)


class InvalidToken(Exception):
    pass


def check_config() -> None:
    """Refuse to boot an AWS deployment on the local-dev identity defaults (audit finding 9)."""
    if settings.hr_mode == "aws":
        if settings.hr_jwt_mode == "local":
            raise RuntimeError("HR_MODE=aws needs HR_JWT_MODE=cognito; local mode would mint admin tokens to anyone")
        if settings.hr_jwt_secret == Settings.model_fields["hr_jwt_secret"].default:
            raise RuntimeError("HR_MODE=aws with the default HR_JWT_SECRET; set a real secret")


async def org_id_by_slug(slug: str) -> UUID:
    from .. import db

    rows = await db.fetch("SELECT id FROM orgs WHERE slug = %s", (slug,))
    if not rows:
        raise InvalidToken(f"unknown org {slug!r}")
    return rows[0]["id"]


OrgResolver = Callable[[str], Awaitable[UUID]]
_group_cache: GroupCache | None = None


def group_cache() -> GroupCache:
    global _group_cache
    if _group_cache is None:
        _group_cache = GroupCache()
    return _group_cache


class JwksClient:
    """Cognito signing keys: cached for `ttl` seconds; a key id not in the cache refetches, at most once per
    `min_refetch` seconds so a stream of bad tokens cannot make the API hit the key endpoint per request."""

    def __init__(
        self,
        url: str,
        *,
        ttl: float = 3600,
        min_refetch: float = 30,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._url, self._ttl, self._min_refetch, self._transport, self._clock = url, ttl, min_refetch, transport, clock
        self._keys: dict = {"keys": []}
        self._fetched_at: float | None = None
        self._lock = asyncio.Lock()

    async def keys_for(self, token: str) -> dict:
        try:
            kid = jwt.get_unverified_header(token).get("kid")
        except Exception as exc:
            raise InvalidToken(str(exc)) from None
        async with self._lock:
            age = None if self._fetched_at is None else self._clock() - self._fetched_at
            known = any(k.get("kid") == kid for k in self._keys["keys"])
            if age is None or age >= self._ttl or (not known and age >= self._min_refetch):
                await self._fetch()
        return self._keys

    async def _fetch(self) -> None:
        self._fetched_at = self._clock()  # a failed fetch also counts, so an outage is not hammered either
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=5) as http:
                res = await http.get(self._url)
                res.raise_for_status()
                self._keys = res.json()
        except Exception:
            log.exception("signing keys unavailable")  # the detail stays here; InvalidToken carries a fixed reason
            raise InvalidToken("signing keys unavailable") from None


_jwks_client: JwksClient | None = None


def jwks_client() -> JwksClient:
    global _jwks_client
    if _jwks_client is None:
        url = f"https://cognito-idp.{settings.cognito_region}.amazonaws.com/{settings.cognito_user_pool_id}"
        _jwks_client = JwksClient(f"{url}/.well-known/jwks.json")
    return _jwks_client


def decode_claims(token: str, audience: str | None = None, jwks: dict | None = None) -> dict:
    """Signature + exp (required) + (cognito) iss/token_use/client_id/scope verified. Returns the raw claims.
    cognito: `jwks` is the key set `jwks_client().keys_for(token)` fetched (the fetch is async, so it is the caller's).
    local: a token with an `aud` is refused unless `audience` names it (a list holding it is fine), and with an
    `audience` a token without one is refused: a service accepts tokens minted for it and no other."""
    try:
        if settings.hr_jwt_mode == "cognito":
            issuer = f"https://cognito-idp.{settings.cognito_region}.amazonaws.com/{settings.cognito_user_pool_id}"
            claims = jwt.decode(
                token,
                jwks or {"keys": []},
                algorithms=["RS256"],
                issuer=issuer,
                options={
                    "require_exp": True,
                    "verify_aud": False,
                },  # access tokens have no `aud`; client_id is checked below
            )
        else:
            claims = jwt.decode(
                token,
                settings.hr_jwt_secret,
                algorithms=["HS256"],
                issuer=LOCAL_ISSUER,
                audience=audience,
                options={"require_exp": True, "require_aud": audience is not None},
            )
    except Exception as exc:
        raise InvalidToken(str(exc)) from None
    if settings.hr_jwt_mode == "cognito":
        if claims.get("token_use") != "access":
            raise InvalidToken("not an access token")
        if claims.get("client_id") != settings.cognito_app_client_id:
            raise InvalidToken("token was issued to another client")
        if REQUIRED_SCOPE not in str(claims.get("scope", "")).split():
            raise InvalidToken(f"token lacks the {REQUIRED_SCOPE} scope")
    return claims


def identity_from_claims(claims: dict) -> tuple[str, str]:
    """(user external_id, org slug). local: `sub`/`org`. cognito: `username` + the one `org:` group
    (an access token names the user `username`; `cognito:username` is an ID-token claim)."""
    if settings.hr_jwt_mode == "cognito":
        user = claims.get("username")
        orgs = [g[len(ORG_GROUP_PREFIX) :] for g in claims.get("cognito:groups", []) if g.startswith(ORG_GROUP_PREFIX)]
        if not user or len(orgs) != 1:
            raise InvalidToken("token needs username and exactly one org:<slug> group")
        return user, orgs[0]
    user, org = claims.get("sub"), claims.get("org")
    if not user or not org:
        raise InvalidToken("token lacks sub/org")
    return user, org


async def verify_token(
    token: str,
    *,
    audience: str | None = None,
    org_resolver: OrgResolver = org_id_by_slug,
    groups: GroupCache | None = None,
) -> Principal:
    keys = await jwks_client().keys_for(token) if settings.hr_jwt_mode == "cognito" else None
    claims = decode_claims(token, audience, keys)
    user, org = identity_from_claims(claims)
    org_id = await org_resolver(org)
    try:
        resolved = await (groups or group_cache()).get(org_id, user)
    except Exception:  # DB down -> no groups -> deny; never trust the token's hint instead
        log.exception("principal resolution failed")  # the detail stays here, never in the exception a caller shows
        raise InvalidToken("principal resolution failed") from None
    iat = claims.get("iat")
    return Principal(
        user_id=user,
        org_id=org_id,
        org_slug=org,
        groups=resolved["groups"],
        roles=resolved["roles"],
        token_issued_at=datetime.fromtimestamp(iat, tz=UTC) if iat else None,
    )
