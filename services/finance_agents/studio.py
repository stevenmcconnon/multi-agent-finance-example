"""LangGraph Studio entry points: the chat turn graph and the month-end close graph, wired offline.

`langgraph.json` at the repo root points Studio here. Run it with `make studio` (docs in observability/README.md).

SECURITY: Studio is a developer tool. It runs a graph for whatever principal (user, organization, roles) you type into
its input box and does not check a token, so it bypasses the token door that every real entry point goes through. Never
expose it beyond localhost. The tool door and the ledger still enforce policy and separation of duties for the typed
principal; they cannot tell that the principal was invented.

In production: the graphs run behind the API, the Model Context Protocol (MCP) server or Temporal, on Postgres
  checkpoints, with a real model gateway and the real ledger.
In this demo: Studio gets the offline fake gateway, the in-process ledger and Studio's own persistence, because it is a
  developer view that must start with the stack down; the chat graph has only the calculator and ticket tools because
  its search and facts tools need Postgres.

Studio supplies its own checkpointer and the dev server refuses a graph that brings one, so both graphs are exported
WITHOUT a checkpointer; `build_*` take one for in-process runs (tests).
"""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver

from .authz import audit
from .close import graph as close
from .close import wiring as close_wiring
from .close.ledger import MemoryLedger
from .close.tools import close_registry, demo_source
from .contracts import Principal
from .filing_assistant import graph as chat
from .filing_assistant import service as chat_service
from .filing_assistant import wiring as chat_wiring
from .gateway import FakeGateway
from .harness import runner
from .harness.registry import ToolRegistry
from .harness.tools import CalculatorTool, CreateTicketTool
from .observability.langsmith_tracing import setup_langsmith


def _offline() -> None:
    """No Postgres: audit rows and idempotency keys stay in memory, as in `close/cli.py`; a test's hooks win."""

    async def sink(*_: Any) -> None:
        return None

    audit.AUDIT_SINK = audit.AUDIT_SINK or sink
    if runner.IDEMPOTENCY is None:
        runner.IDEMPOTENCY = {}


_understand = chat.understand


async def _understand_from_minimal(state: chat.TurnState) -> dict[str, Any]:
    """Studio input is `{principal, question, thread_id}`. The rest of a turn's starting state (a clock-based deadline
    among it) is what `run_turn` builds, so it is filled here instead of typed into a box where it would go stale."""
    start = chat_service._initial(Principal(**state["principal"]), state["question"], state["thread_id"])
    full: Any = {**start, **state}
    return {**{k: v for k, v in start.items() if k not in state}, **await _understand(full)}


def build_chat_graph(checkpointer: BaseCheckpointSaver | None = None) -> Any:
    _offline()
    wiring: dict[str, Any] = {
        "gateway": FakeGateway(),
        "registry": ToolRegistry([CalculatorTool(), CreateTicketTool()]),
        "checkpointer": MemorySaver(),
    }
    chat_wiring.configure(**wiring)
    chat.understand = _understand_from_minimal  # graph.py's builder reads this name when it compiles; restored below
    try:
        compiled = chat._graph()
    finally:
        chat.understand = _understand
        chat_wiring.configure(**wiring)  # drops the cached graph that holds the Studio node; the wiring stays
    # checkpointer: none given, so Studio's own persistence, not wiring's MemorySaver; table in close/wiring.py
    return compiled.builder.compile(checkpointer=checkpointer)


async def _approve_as_typed(state: close.CloseState) -> dict[str, Any]:
    """Studio's resume box takes one JSON value, not graph.py's `Command(update=...)`, so the approver rides in the
    resume value and is moved into state here. It is parsed as a Principal, so a malformed one fails loudly."""
    out = await _approve(state)
    decision = dict(out["decision"])
    approver = Principal(**decision.pop("approver")).model_dump(mode="json")
    return {"decision": decision, "approver": approver}


_approve = close.approve


def build_close_graph(checkpointer: BaseCheckpointSaver | None = None) -> Any:
    _offline()
    wiring: dict[str, Any] = {
        "gateway": FakeGateway(),
        "registry": close_registry(books=demo_source, ledger=MemoryLedger()),
        "checkpointer": MemorySaver(),
        "books": demo_source,
    }
    close_wiring.configure(**wiring)
    close.approve = _approve_as_typed  # graph.py's builder reads this name when it compiles; restored below
    try:
        compiled = close._graph()
    finally:
        close.approve = _approve
        close_wiring.configure(**wiring)  # drops the cached graph that holds the Studio node; the wiring stays
    return compiled.builder.compile(checkpointer=checkpointer)


setup_langsmith(private=True)  # a no-op unless LANGSMITH_TRACING=true and a key are set; the typed close holds amounts
chat_graph = build_chat_graph()
close_graph = build_close_graph()
