"""The HTTP API, exactly the routes in docs/CONTRACTS.md.

    uv run uvicorn finance_agents.api.app:app --port 8000

This module owns app creation: lifespan boot and shutdown, CORS, tracing and the router includes. The routes are in
api/routes/ (system, chat, close, documents) and the bearer-token dependency is api/dependencies.py. It holds no route.

Bearer JWT -> harness.identity.verify_token -> Principal (401 on any failure). Turns stream as SSE
(`event` = TurnEvent.type, `data` = JSON). /documents reuses the retrieval ACL predicate verbatim.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .. import db
from ..close import seed as close_seed
from ..close import wiring as close_wiring
from ..config import settings
from ..filing_assistant import wiring as filing_wiring
from ..harness.identity import check_config
from ..limits import BodyLimitMiddleware
from ..observability import setup_otel
from .routes import chat, close, documents, system

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    check_config()  # an aws task on local-dev identity defaults dies here, before it serves a request
    try:
        await db.pool()
    except Exception as exc:  # the process stays up so /healthz can say what is wrong (it answers 503)
        log.error("startup degraded (db): %s", exc)
    await filing_wiring.startup()  # raises in aws mode without a checkpointer; local mode falls back to MemorySaver
    # In production: the close's approvals live in Postgres, so a restart or another API task can take the decision.
    # In this demo: the same, when the database answers; else the close keeps MemorySaver, because it must run offline.
    await close_wiring.startup()
    # In local mode with the offline model, earlier months get their history in the background (close/seed.py).
    seeding = close_seed.at_startup()
    yield
    if seeding:
        seeding.cancel()
    await close_wiring.shutdown()
    await filing_wiring.shutdown()
    await db.close_pool()


app = FastAPI(title="multi-agent-finance-example", lifespan=lifespan)
app.add_middleware(BodyLimitMiddleware)  # 413 before the body is read; see limits.py
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.hr_cors_origins.split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
setup_otel(app)
for router in (system.router, chat.router, documents.router, close.router):
    app.include_router(router)
