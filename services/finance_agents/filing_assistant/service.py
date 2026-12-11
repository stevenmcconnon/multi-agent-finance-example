"""The filing assistant's public entry points (docs/CONTRACTS.md): `run_turn`, `stream_turn`, `approve` and `replay`,
with what they need: thread ownership (a thread belongs to the principal who started it), the event stream and its
error events, and the checkpoint key.

It deliberately holds no node and no topology (filing_assistant/graph.py) and no dependency wiring
(filing_assistant/wiring.py). The API, the evals and Studio's tests all come through here.

The checkpointer is handed `filing:<thread_id>` (see `_config`), because the close graph shares the same Postgres saver
and its own key space; every outside surface (API, ownership, audit, traces, replay) keeps the caller's plain id.
"""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import asdict
from typing import Any

from langgraph.types import Command

from ..contracts import Answer, Principal, TurnEvent
from ..harness.budget import BudgetExceeded, TurnBudget
from ..harness.errors import PUBLIC_MESSAGES, public_code
from ..observability import usage
from .graph import TurnState, _graph

log = logging.getLogger(__name__)

CHECKPOINT_PREFIX = "filing:"


# ---------- entry points (docs/CONTRACTS.md) ----------
def _initial(principal: Principal, question: str, thread_id: str) -> TurnState:
    return {
        "principal": principal.model_dump(mode="json"),
        "question": question,
        "thread_id": thread_id,
        "started": time.time(),
        "understood": {},
        "policy": {},
        "verification": {},
        "chunks": [],
        "facts": [],
        "draft": "",
        "answer": None,
        "planned_tools": [],
        "offered": [],
        "declined": False,
        "attempts": 0,
        "budget": asdict(TurnBudget()),
        "events": [],
    }


def _config(thread_id: str) -> dict[str, Any]:
    """The one place a config is built: the saver's key is prefixed, the thread id everywhere else is not."""
    return {"configurable": {"thread_id": f"{CHECKPOINT_PREFIX}{thread_id}"}}


async def _assert_owner(principal: Principal, thread_id: str) -> Any:
    """A thread belongs to the principal who started it; anyone else gets PermissionError (API: 403)."""
    snap = await _graph().aget_state(_config(thread_id))
    owner = (snap.values or {}).get("principal")
    if owner and (owner["user_id"] != principal.user_id or owner["org_id"] != str(principal.org_id)):
        raise PermissionError(f"thread {thread_id} belongs to another principal")
    return snap


def _to_events(update: dict[str, Any]) -> Iterator[TurnEvent]:
    for node, delta in update.items():
        if node == "__interrupt__":
            for intr in delta:
                yield TurnEvent(type="hitl", data=intr.value)
        else:
            for e in (delta or {}).get("events", []):
                yield TurnEvent(**e)


async def _stream(inp: Any, thread_id: str) -> AsyncIterator[TurnEvent]:
    try:
        async for update in _graph().astream(inp, _config(thread_id), stream_mode="updates"):
            for ev in _to_events(update):
                yield ev
    except BudgetExceeded as exc:
        yield TurnEvent(type="error", data={"code": "budget_exceeded", "message": str(exc)})
    except Exception as exc:
        log.exception("turn failed thread=%s", thread_id)
        code = public_code(exc, "turn_failed")  # the exception text stays in the log above, never in the stream
        yield TurnEvent(type="error", data={"code": code, "message": PUBLIC_MESSAGES[code]})


async def run_turn(principal: Principal, question: str, thread_id: str) -> Answer:
    await _assert_owner(principal, thread_id)
    usage.begin("chat", principal, thread_id)
    result = await _graph().ainvoke(_initial(principal, question, thread_id), _config(thread_id))
    if result.get("answer"):
        return Answer(**result["answer"])
    snap = await _graph().aget_state(_config(thread_id))
    pending: dict[str, Any] = next((i.value for t in snap.tasks for i in t.interrupts), {})
    return Answer(
        text=f"Approval required for {pending.get('tool')}; resume with approve().",
        citations=[],
        confidence=0.0,
        abstained=True,
        reason="approval_pending",
        thread_id=thread_id,
    )


async def stream_turn(principal: Principal, question: str, thread_id: str) -> AsyncIterator[TurnEvent]:
    await _assert_owner(principal, thread_id)
    usage.begin("chat", principal, thread_id)
    async for ev in _stream(_initial(principal, question, thread_id), thread_id):
        yield ev


async def approve(principal: Principal, thread_id: str, approved: bool, note: str | None) -> AsyncIterator[TurnEvent]:
    snap = await _assert_owner(principal, thread_id)
    usage.begin("chat", principal, thread_id)
    if not any(t.interrupts for t in snap.tasks):
        yield TurnEvent(type="error", data={"code": "nothing_pending", "message": "no approval is pending"})
        return
    # The write runs as the approver is NOW (roles may have changed while the thread waited), never as saved.
    resume: Any = Command(
        resume={"approved": approved, "note": note}, update={"principal": principal.model_dump(mode="json")}
    )
    async for ev in _stream(resume, thread_id):
        yield ev


async def replay(principal: Principal, thread_id: str) -> list[dict]:
    await _assert_owner(principal, thread_id)
    out: list[dict] = []
    async for snap in _graph().aget_state_history(_config(thread_id)):
        v = snap.values or {}
        out.append(
            {
                "checkpoint_id": snap.config["configurable"]["checkpoint_id"],
                "step": snap.metadata.get("step") if snap.metadata else None,
                "node": v.get("node") or "__start__",
                "state_summary": {
                    "intent": (v.get("understood") or {}).get("intent"),
                    "allowed": (v.get("policy") or {}).get("allow"),
                    "chunks": len(v.get("chunks") or []),
                    "facts": len(v.get("facts") or []),
                    "attempts": v.get("attempts", 0),
                    "planned_tools": [c["tool"] for c in v.get("planned_tools") or []],
                    "answered": bool(v.get("answer")),
                    "abstained": (v.get("answer") or {}).get("abstained"),
                    "next": list(snap.next),
                },
                "at": snap.created_at,
            }
        )
    out.reverse()
    return out
