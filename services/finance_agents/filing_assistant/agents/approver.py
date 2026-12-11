"""Approver (human): a write or money call stops at `interrupt()` until `approve()` resumes the thread (node `act`).

It owns suspending the turn and auditing the decision. It deliberately decides nothing and runs no tool: the
Researcher asks it, and the tool still goes through `harness.runner.run_tool`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from langgraph.types import interrupt

from ...authz import audit
from ...contracts import ToolCall
from .plumbing import Kind, principal_of

if TYPE_CHECKING:
    from ..graph import TurnState


class Approver:
    """Human: a write/money call stops at interrupt() until approve() resumes the thread with the decision."""

    name: ClassVar[str] = "Approver"
    kind: ClassVar[Kind] = "human"

    async def ask(self, state: TurnState, call: ToolCall) -> bool:
        decision = interrupt(
            {
                "tool": call.tool,
                "arguments": call.arguments,
                "reason": "write tool: a human must approve before it runs",
            }
        )
        approved = isinstance(decision, dict) and bool(decision.get("approved"))
        note = decision.get("note") if isinstance(decision, dict) else None
        await audit.record(
            "hitl",
            principal_of(state),
            {"tool": call.tool, "arguments": call.arguments, "approved": approved, "note": note},
            state["thread_id"],
        )
        return approved
