"""Adapter: the registry's tools as LangChain `StructuredTool`s, for a LangChain or LangGraph agent we do not own.

This lives at the edge of the system, not in its core, consistent with ADR 0006 (LangGraph orchestrates; no LangChain
retrieval abstractions): the registry, the runner and the ports know nothing about LangChain, and nothing in the core
imports this module. It borrows only the tool interface so a foreign agent can call our tools.

Every call goes through `runner.run_tool`, never the tool's `run`: the same Cedar check, approval gate, idempotency,
circuit breaker and audit row as the close graph gets. The adapter never passes `approved=True`, so a write or money
tool answers `approval_required` to a LangChain agent; approval stays a person's act (see close/service.py `decide`).
A refusal is a returned result (`ok=False`, `error`), not an exception, so a model can read it and stop.

The tool list is the whole registry, not filtered by role, as the MCP HTTP server does: Cedar refuses at call time and
is the authority, and a hidden tool would make a denial untestable.
shortcut: `ToolSpec` carries only the JSON Schema of the input, not the Pydantic class, so `args_schema` is that JSON
Schema (LangChain accepts a dict) and LangChain does not validate arguments; the tool validates its own input and
returns a refusal. Upgrade by putting the input model on the spec.
"""

from __future__ import annotations

from typing import Any

from langchain_core.tools import StructuredTool

from ..contracts import Principal, ToolCall, ToolSpec
from .registry import ToolRegistry
from .runner import run_tool


def _as_tool(spec: ToolSpec, registry: ToolRegistry, principal: Principal, thread_id: str) -> StructuredTool:
    async def call(**arguments: Any) -> dict[str, Any]:
        result = await run_tool(principal, ToolCall(tool=spec.name, arguments=arguments), thread_id, registry)
        return result.model_dump(mode="json")

    return StructuredTool(
        name=spec.name,
        description=f"{spec.description} (risk: {spec.risk.value})",
        args_schema=spec.input_schema,
        coroutine=call,
    )


def as_langchain_tools(registry: ToolRegistry, principal: Principal, *, thread_id: str) -> list[StructuredTool]:
    return [_as_tool(registry.get(name).spec, registry, principal, thread_id) for name in registry.names()]
