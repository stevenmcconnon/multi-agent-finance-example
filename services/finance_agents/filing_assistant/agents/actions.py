"""The action door: a write request outside the offered menu still reaches Cedar, and what an action's result says.

Owns `door_calls` (rebuild a call for a write or money tool the caller was NOT offered) and `outcome` (a write call's
result as a sentence and an `Answer.reason`). It deliberately runs nothing: researcher.py sends the calls through
`harness.runner.run_tool`, and Cedar, not this file, decides every refusal.

Example, for a viewer who asks "Create a ticket for the late 10-K":

  request -> hidden menu -> Cedar refusal
  1. the viewer's menu has no `create_ticket`, so the model never sees it and cannot plan it;
  2. `door_calls` finds "ticket" in the question and rebuilds `create_ticket(title=<question>)` anyway;
  3. `run_tool` asks Cedar, which refuses (`forbidden`) and writes an audit row;
  4. `outcome` says "Your role (viewer) may not create tickets; that needs the admin role. Nothing was changed."
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...contracts import AnswerReason, RiskLevel, ToolCall, ToolResult
from ...harness.errors import PUBLIC_MESSAGES
from ...harness.registry import ToolRegistry
from .plumbing import principal_of

if TYPE_CHECKING:
    from ..graph import TurnState

HITL_RISKS = {RiskLevel.write, RiskLevel.money}


def risk_of(registry: ToolRegistry, tool: str) -> RiskLevel:
    """Unknown to the registry -> treated as read; run_tool's Cedar check refuses it anyway."""
    try:
        return registry.get(tool).spec.risk
    except KeyError:
        return RiskLevel.read


def door_calls(registry: ToolRegistry, question: str, offered: list[str]) -> list[ToolCall]:
    """Write tools this caller was NOT offered that the question names, as calls the door will refuse.
    shortcut: the tool is matched by the noun in its name ("ticket" for create_ticket); with many write tools,
    have the understand step name the requested tool."""
    q = question.lower()
    return [
        ToolCall(tool=name, arguments={"title": question[:200]})
        for name in registry.names()
        if name not in offered and risk_of(registry, name) in HITL_RISKS and name.split("_")[-1] in q
    ]


def outcome(registry: ToolRegistry, state: TurnState, call: ToolCall, res: ToolResult) -> tuple[str, AnswerReason]:
    """A write call's result as (sentence a person can read, Answer.reason)."""
    noun = call.tool.split("_")[-1]
    if res.ok:
        out = res.output if isinstance(res.output, dict) else {}
        if "ticket_id" in out:
            return f"Ticket {out['ticket_id']} created: {out.get('title', '')}.", "action_done"
        return f"{call.tool} completed.", "action_done"
    if res.error == "forbidden":
        roles = ", ".join(principal_of(state).roles) or "none"
        needs = " or ".join(registry.get(call.tool).spec.required_roles) or "a permitted"
        verb = call.tool.replace("_", " ")
        return (
            f"Your role ({roles}) may not {verb}s; that needs the {needs} role. Nothing was changed.",
            "action_forbidden",
        )
    # a stable code gets its fixed message; a business code (e.g. approval_required) is shown as the code
    return f"The {noun} request failed: {PUBLIC_MESSAGES.get(res.error or '', f'{res.error}.')}", "action_failed"
