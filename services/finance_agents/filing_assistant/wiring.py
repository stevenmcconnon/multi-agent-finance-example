"""The filing assistant's injected dependencies and the checkpointer's lifecycle: the model gateway, the tool registry
and the LangGraph checkpointer, each built lazily and replaceable by `configure` (tests, Studio, the evals), and
`startup`/`shutdown`, which open and close the Postgres checkpointer for the API.

It deliberately holds no topology and no node (filing_assistant/graph.py) and no run/stream/approve/replay
(filing_assistant/service.py). It is its own module because both of those need these dependencies, and neither may
import the other first.

In production: AsyncPostgresSaver on the control-plane database; with HR_MODE=aws, no checkpointer means no boot, the
    task dies and the load balancer never routes to it.
In this demo: the same saver when the database answers, else a per-process MemorySaver with a warning, so the API
    runs without Postgres.
"""

from __future__ import annotations

import logging
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver

from ..config import settings
from ..gateway import get_gateway
from ..harness.registry import ToolRegistry
from ..harness.tools import default_registry
from ..interfaces import ModelGateway

log = logging.getLogger(__name__)

_gateway: ModelGateway | None = None
_registry: ToolRegistry | None = None
_checkpointer: BaseCheckpointSaver | None = None
_saver_cm: Any = None
_compiled: Any = None


def configure(
    *,
    gateway: ModelGateway | None = None,
    registry: ToolRegistry | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
) -> None:
    global _gateway, _registry, _checkpointer, _compiled
    _gateway, _registry, _checkpointer, _compiled = gateway, registry, checkpointer, None


def _gw() -> ModelGateway:
    global _gateway
    if _gateway is None:
        _gateway = get_gateway()
    return _gateway


def _reg() -> ToolRegistry:
    global _registry
    if _registry is None:
        _registry = default_registry()
    return _registry


async def startup() -> None:
    """API boot: the Postgres checkpointer and its tables (idempotent).

    In production (HR_MODE=aws): no checkpointer means no boot; the task dies and the ALB never routes to it.
    In this demo (local): a per-process MemorySaver with a warning, so the API runs without Postgres.
    """
    global _checkpointer, _saver_cm, _compiled
    if _checkpointer is None:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        try:
            _saver_cm = AsyncPostgresSaver.from_conn_string(settings.database_url)
            saver = await _saver_cm.__aenter__()
            await saver.setup()
        except Exception as exc:
            _saver_cm = None
            if settings.hr_mode != "local":
                raise RuntimeError(f"checkpointer unavailable: {exc}") from exc
            log.warning("checkpointer unavailable (%s); local mode falls back to MemorySaver", exc)
            saver = MemorySaver()
        _checkpointer = saver
        _compiled = None


async def shutdown() -> None:
    global _checkpointer, _saver_cm, _compiled
    if _saver_cm is not None:
        await _saver_cm.__aexit__(None, None, None)
    _checkpointer = _saver_cm = _compiled = None
