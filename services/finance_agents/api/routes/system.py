"""The routes that need no conversation: health, the model configuration, the local dev token and the caller's identity.

They deliberately start no agent and touch no thread. `/healthz`, `/config` and `/auth/dev-token` need no bearer token.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ... import db
from ...config import settings
from ...contracts import ModelRole, Principal
from ...filing_assistant import wiring
from ...harness import devtoken
from ...retrieval import get_embedder, get_reranker
from ..dependencies import Caller

router = APIRouter()


class DevTokenBody(BaseModel):
    user: str


@router.get("/healthz")
async def healthz() -> JSONResponse:
    ok_db = await db.ping()
    try:
        import redis.asyncio as aioredis

        r = aioredis.from_url(settings.redis_url, socket_connect_timeout=2)
        ok_redis = bool(await r.ping())
        await r.aclose()
    except Exception:
        ok_redis = False
    ok = ok_db and ok_redis
    return JSONResponse({"ok": ok, "db": ok_db, "redis": ok_redis}, status_code=200 if ok else 503)


@router.get("/config")
async def config() -> dict[str, Any]:
    """Which models this deployment runs (no auth, no secrets), so the web app can say so on screen and the
    offline stub is never mistaken for a language model. Building the adapters loads no model weights."""
    gw = wiring._gw()
    per_role = getattr(gw, "models", {})  # BedrockGateway: a model id per role; the stub has one name
    stub = getattr(gw, "model_name", type(gw).__name__)
    return {
        "model_backend": settings.hr_model_backend,
        "models": {
            "generate": per_role.get(ModelRole.generate, stub),
            "verify": per_role.get(ModelRole.verify, stub),
            "embed": get_embedder().model_name,
            "rerank": get_reranker().model_name,
        },
        "auth_mode": settings.hr_jwt_mode,
    }


@router.post("/auth/dev-token")
async def dev_token(body: DevTokenBody) -> dict[str, str]:
    if settings.hr_jwt_mode != "local":
        raise HTTPException(404, "not found")
    try:
        return {"token": devtoken.mint(body.user)}
    except KeyError as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("/me")
async def me(principal: Caller) -> Principal:
    return principal
