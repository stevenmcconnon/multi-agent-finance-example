"""The close's injected dependencies and the checkpointer's lifecycle: the model gateway, the tool registry, the books
source, the ledger the period listing reads (close/period_state.py) and the LangGraph checkpointer, each built lazily
and replaceable by `configure` (tests, Studio, the replay), and `startup`/`shutdown`, which open and close the Postgres
checkpointer for the API.

It deliberately holds no topology and no node (close/graph.py) and no start/decide/status (close/service.py). It is
its own module because both of those need these dependencies, and neither may import the other first.

Which entry point ends up with which checkpointer (a per-process MemorySaver is lost when the process exits):

  entry point                            checkpointer                          why
  API (`api/app.py` lifespan)            AsyncPostgresSaver                    lifespan calls `startup()`
                                         MemorySaver: no database, local mode  `startup()` logs, keeps memory
                                         no boot: no database, aws mode        `startup()` raises
  command line (`close/cli.py`)          MemorySaver                           never calls `startup()`
  tests                                  the MemorySaver each test injects     `configure(checkpointer=...)`
  Temporal worker (`close/workflow.py`)  MemorySaver                           no worker calls `startup()`, so
                                                                               prepare and decide share a process
  A2A server (`a2a/app.py` `build_app`)  MemorySaver                           no lifespan calls `startup()`
  events worker (`events/cli.py`)        MemorySaver                           `service.start_close` in process
  LangGraph Studio (`studio.py`)         Studio's own persistence              exported without one; skips
                                                                               close/service.py and its key prefix

Every path through close/service.py stores the close under `close:<thread id>` (`service._checkpoint_id`), because
the API's filing chat shares the Postgres saver with its own `filing:` prefix.

In production: AsyncPostgresSaver as the checkpointer, so any worker can resume an approval days later.
In this demo: the API's `startup()` opens the same AsyncPostgresSaver when the database answers; otherwise, and in
    every process that does not call it (the rows above marked MemorySaver), a per-process MemorySaver,
    because the close must run with the database down.
"""

from __future__ import annotations

import logging
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver

from ..config import settings
from ..gateway import get_gateway
from ..harness.registry import ToolRegistry
from ..interfaces import ModelGateway
from .ledger import Ledger, get_ledger
from .memory import MemoryStore
from .memory import configure as configure_memory
from .tools import BooksSource, close_registry, demo_source

log = logging.getLogger(__name__)

# ---------- wiring (tests inject; defaults are built lazily) ----------
_gateway: ModelGateway | None = None
_registry: ToolRegistry | None = None
_books: BooksSource | None = None
_ledger: Ledger | None = None
_checkpointer: BaseCheckpointSaver | None = None
_saver_cm: Any = None
_compiled: Any = None


def configure(
    *,
    gateway: ModelGateway | None = None,
    registry: ToolRegistry | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
    books: BooksSource | None = None,
    memory: MemoryStore | None = None,
    ledger: Ledger | None = None,
) -> None:
    """`books` must be the source `registry` was built with: the Reviewer and the report read the books directly.
    `ledger` must be the ledger `registry` was built with: the period listing checks each close against it.
    `memory` sets the close memory store; a bare `configure()` resets it too, so one call restores every default."""
    global _gateway, _registry, _checkpointer, _books, _ledger, _compiled
    _gateway, _registry, _checkpointer, _books, _ledger, _compiled = (
        gateway,
        registry,
        checkpointer,
        books,
        ledger,
        None,
    )
    if memory or not (gateway or registry or checkpointer or books or ledger):
        configure_memory(memory)


async def startup() -> None:
    """API boot: the Postgres checkpointer and its tables (idempotent), the filing chat's pattern.
    An injected checkpointer is kept. With no database, local mode keeps the per-process MemorySaver; aws mode raises.

    In production: AsyncPostgresSaver on the control-plane database, so a close waiting for approval survives a restart
        and any API task can take the decision.
    In this demo: the same saver when `make up` runs Postgres, else MemorySaver, because the close must run offline.
    """
    global _checkpointer, _saver_cm, _compiled
    if _checkpointer is not None:
        return
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    try:
        _saver_cm = AsyncPostgresSaver.from_conn_string(settings.database_url)
        saver = await _saver_cm.__aenter__()
        await saver.setup()
    except Exception as exc:
        _saver_cm = None
        if settings.hr_mode != "local":
            raise RuntimeError(f"close checkpointer unavailable: {exc}") from exc
        log.warning("close checkpointer unavailable (%s); local mode keeps MemorySaver", exc)
        return
    _checkpointer, _compiled = saver, None


async def shutdown() -> None:
    """Closes the saver `startup` opened; an injected checkpointer is left alone."""
    global _checkpointer, _saver_cm, _compiled
    if _saver_cm is not None:
        await _saver_cm.__aexit__(None, None, None)
        _checkpointer = _saver_cm = _compiled = None


def _gw() -> ModelGateway:
    global _gateway
    _gateway = _gateway or get_gateway()
    return _gateway


def _reg() -> ToolRegistry:
    global _registry
    _registry = _registry or close_registry()
    return _registry


def _src() -> BooksSource:
    return _books or demo_source


def _ldg() -> Ledger:
    return _ledger or get_ledger()
