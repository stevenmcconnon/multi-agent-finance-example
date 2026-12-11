"""How an agent reads the run state and reaches a tool: the principal and the (entity, period) arguments that every
node starts from, and one call through `harness.runner.run_tool` (policy, approval, idempotency, audit).

It deliberately holds no finding logic and no text handling (close/presentation.py) and no agent.
"""

from __future__ import annotations

from typing import Any

from ...contracts import Principal, ToolCall, ToolResult
from ...harness.registry import ToolRegistry
from ...harness.runner import run_tool


def _principal(state: dict[str, Any]) -> Principal:
    return Principal(**state["principal"])


def _args(state: dict[str, Any]) -> dict[str, str]:
    return {"entity": state["entity"], "period": state["period"]}


async def _call(
    registry: ToolRegistry, principal: Principal, state: dict[str, Any], tool: str, arguments: dict[str, Any]
) -> ToolResult:
    return await run_tool(principal, ToolCall(tool=tool, arguments=arguments), state["thread_id"], registry)


def _failed(res: ToolResult) -> dict[str, Any]:
    return {"errors": [f"{res.tool}: {res.error}"]}
