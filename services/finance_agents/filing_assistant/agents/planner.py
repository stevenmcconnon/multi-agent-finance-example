"""Planner (model): understands the question and picks the tools (graph nodes `understand` and `plan`).

It owns the two planning model calls and the cap of the plan at the turn's remaining tool-call budget. It deliberately
runs no tool (Researcher) and decides no permission: the menu it plans from is `registry.specs_for(principal)`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from ...contracts import ToolCall, UnderstoodQuery
from ...harness.budget import TurnBudget
from ...harness.registry import ToolRegistry
from ...interfaces import ModelGateway
from .plumbing import Kind, principal_of

if TYPE_CHECKING:
    from ..graph import TurnState


class Planner:
    """Model: understands the question (role `understand`) and picks tools (role `plan`, Bedrock Converse tool
    use) from the specs this principal's roles may use; the turn budget caps how many."""

    name: ClassVar[str] = "Planner"
    kind: ClassVar[Kind] = "model"

    def __init__(self, gateway: ModelGateway, registry: ToolRegistry) -> None:
        self.gateway, self.registry = gateway, registry

    async def understand(self, question: str) -> UnderstoodQuery:
        return await self.gateway.understand(question)

    async def plan(self, state: TurnState) -> tuple[list[ToolCall], list[str]]:
        """Returns (planned calls, names of the tools offered)."""
        specs = self.registry.specs_for(principal_of(state))
        calls = await self.gateway.plan(state["question"], UnderstoodQuery(**state["understood"]), specs)
        budget = TurnBudget(**state["budget"])
        return calls[: max(budget.tool_calls - budget.tool_calls_used, 0)], [t.name for t in specs]
