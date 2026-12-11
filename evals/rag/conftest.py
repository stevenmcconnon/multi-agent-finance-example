"""Fixtures for the eval suites: the real LangGraph turn (MemorySaver, FakeGateway) over corpus.py's fake stores.

What is real: finance_agents.filing_assistant (graph nodes, routing, HITL interrupt), harness.runner.run_tool (Cedar,
idempotency, retries, breakers, audit), the Cedar policies in db/policies, the FakeGateway, MemorySaver.
What is faked: the SQL (corpus.FakeRetriever / corpus.FakeFactStore apply the predicate of retrieval/sql.py in
Python). tests/test_retrieval.py proves the SQL itself.
"""

from __future__ import annotations

import pytest
from corpus import FakeFactStore, FakeRetriever
from finance_agents.filing_assistant import wiring
from finance_agents.gateway import FakeGateway
from finance_agents.harness import runner
from finance_agents.harness.registry import ToolRegistry
from finance_agents.harness.tools import CalculatorTool, CreateTicketTool, FactsSqlTool, SearchDocumentsTool
from langgraph.checkpoint.memory import MemorySaver


@pytest.fixture(scope="session", autouse=True)
def wire_graph():
    """The real graph with MemorySaver, FakeGateway and the fake stores, exactly as tests/filing_helpers.py wires it."""
    registry = ToolRegistry(
        [SearchDocumentsTool(FakeRetriever()), FactsSqlTool(FakeFactStore()), CalculatorTool(), CreateTicketTool()]
    )
    wiring.configure(checkpointer=MemorySaver(), registry=registry, gateway=FakeGateway())
    runner.IDEMPOTENCY = {}
    yield
    wiring.configure()
    runner.IDEMPOTENCY = None
