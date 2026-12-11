"""Shared offline wiring for the gateway tests: three tool specs and the planning call both files make."""

from __future__ import annotations

from finance_agents.contracts import RiskLevel, ToolSpec
from finance_agents.gateway.offline_understanding import understand_heuristic

SEARCH = ToolSpec(name="search_documents", description="search", input_schema={"type": "object"})
FACTS = ToolSpec(name="facts_sql", description="facts", input_schema={"type": "object"})
TICKET = ToolSpec(name="create_ticket", description="ticket", input_schema={"type": "object"}, risk=RiskLevel.write)
ALL = [SEARCH, FACTS, TICKET]


async def plan(gw, question, tools):
    return await gw.plan(question, understand_heuristic(question), tools)
