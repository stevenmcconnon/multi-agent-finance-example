"""Close checkpointer wiring: the database saver at startup, thread-id isolation, and survival of a restart."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

import operator
from typing import Annotated, TypedDict

import pytest
from close_helpers import ALICE, CAROL, ENTITY, PERIOD, reset_graph, setup
from finance_agents.close import graph, service, wiring
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import (
    close_registry,
    demo_source,
)
from finance_agents.gateway import FakeGateway
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph


class _Saver(MemorySaver):
    """Stands in for AsyncPostgresSaver: the same saver interface, with the `setup` the real one runs once."""

    ready = False

    async def setup(self) -> None:
        self.ready = True


class _Opened:
    def __init__(self) -> None:
        self.saver, self.closed = _Saver(), False

    async def __aenter__(self) -> _Saver:
        return self.saver

    async def __aexit__(self, *exc) -> None:
        self.closed = True


async def test_startup_gives_the_close_the_database_checkpointer_and_shutdown_closes_it(monkeypatch):
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    opened = _Opened()
    monkeypatch.setattr(AsyncPostgresSaver, "from_conn_string", lambda url: opened)
    registry = close_registry(books=demo_source, ledger=MemoryLedger())
    wiring.configure(gateway=FakeGateway(), registry=registry, books=demo_source)
    await wiring.startup()
    assert wiring._checkpointer is opened.saver and opened.saver.ready
    started = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    assert opened.saver.get_tuple(service._config("t1")) is not None  # the run is in that saver
    assert (await service.decide(CAROL, "t1", [e["id"] for e in started["package"]["entries"]]))["status"] == "closed"
    await wiring.shutdown()
    assert opened.closed and wiring._checkpointer is None


class _Chat(TypedDict):  # module level: the graph resolves its annotations by name
    turns: Annotated[list[str], operator.add]


async def test_a_close_and_another_graph_on_one_saver_never_share_a_checkpoint_under_the_same_thread_id():
    """The API's filing chat and close use one Postgres saver: each prefixes the thread id it hands the checkpointer,
    and every surface outside the checkpointer (paths, the report, ownership, audit) keeps the caller's plain id."""
    saver = MemorySaver()
    ledger = MemoryLedger()
    registry = close_registry(books=demo_source, ledger=ledger)
    wiring.configure(gateway=FakeGateway(), registry=registry, checkpointer=saver, books=demo_source)
    started = await service.start_close(ALICE, ENTITY, PERIOD, "shared")
    other = StateGraph(_Chat)
    other.add_node("say", lambda _: {"turns": ["hello"]})
    other.add_edge(START, "say")
    other.add_edge("say", END)
    chat = other.compile(checkpointer=saver)
    await chat.ainvoke({"turns": []}, {"configurable": {"thread_id": "filing:shared"}})

    assert {c.config["configurable"]["thread_id"] for c in saver.list(None)} == {"close:shared", "filing:shared"}
    assert started["thread_id"] == "shared" and await service.status(CAROL, "shared") == started
    assert "turns" not in (await graph._graph().aget_state(service._config("shared"))).values
    assert set((await chat.aget_state({"configurable": {"thread_id": "filing:shared"}})).values) == {"turns"}
    done = await service.decide(CAROL, "shared", [e["id"] for e in started["package"]["entries"]])
    assert done["status"] == "closed" and done["thread_id"] == "shared"
    assert (await chat.aget_state({"configurable": {"thread_id": "filing:shared"}})).values == {"turns": ["hello"]}


async def test_startup_keeps_an_injected_checkpointer(monkeypatch):
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    def never(url):
        raise AssertionError("an injected checkpointer is never replaced")

    monkeypatch.setattr(AsyncPostgresSaver, "from_conn_string", never)
    setup()
    injected = wiring._checkpointer
    await wiring.startup()
    await wiring.shutdown()
    assert wiring._checkpointer is injected


async def test_startup_without_postgres_keeps_memory_locally_and_refuses_in_aws(monkeypatch):
    monkeypatch.setattr(wiring.settings, "database_url", "postgresql://x:x@127.0.0.1:1/x")
    monkeypatch.setattr(wiring.settings, "hr_mode", "aws")
    wiring.configure(gateway=FakeGateway(), registry=close_registry(ledger=MemoryLedger()), books=demo_source)
    with pytest.raises(RuntimeError):
        await wiring.startup()
    monkeypatch.setattr(wiring.settings, "hr_mode", "local")
    await wiring.startup()
    assert (await service.start_close(ALICE, ENTITY, PERIOD, "t1"))["status"] == "awaiting_approval"
    assert isinstance(graph._graph().checkpointer, MemorySaver)
    await wiring.shutdown()


def _db_reachable() -> bool:
    import asyncio
    import os

    from finance_agents import db

    try:
        return asyncio.run(db.ping(os.environ.get("DATABASE_URL")))
    except Exception:
        return False


@pytest.mark.skipif(not _db_reachable(), reason="DATABASE_URL not reachable")
async def test_a_close_survives_a_restart_on_the_postgres_checkpointer(monkeypatch):
    import os
    import uuid

    if url := os.environ.get("DATABASE_URL"):
        monkeypatch.setattr(wiring.settings, "database_url", url)
    ledger, thread = MemoryLedger(), f"durable-{uuid.uuid4().hex}"

    async def boot() -> None:
        wiring.configure(gateway=FakeGateway(), registry=close_registry(ledger=ledger), books=demo_source)
        await wiring.startup()

    await boot()
    started = await service.start_close(ALICE, ENTITY, PERIOD, thread)
    await wiring.shutdown()
    await boot()  # a new process: nothing in memory, the approval comes back from Postgres
    assert (await service.status(CAROL, thread))["status"] == "awaiting_approval"
    done = await service.decide(CAROL, thread, [e["id"] for e in started["package"]["entries"]])
    await wiring.shutdown()
    assert done["status"] == "closed"
