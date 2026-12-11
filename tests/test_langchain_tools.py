"""The LangChain adapter: a foreign agent's tool call still goes through `run_tool` (policy, approval, audit)."""

from __future__ import annotations

from uuid import UUID

import pytest
from finance_agents.close import books as bk
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry
from finance_agents.contracts import Principal
from finance_agents.harness.langchain_tools import as_langchain_tools

ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance"], roles=["analyst"])
BOB = Principal(user_id="bob", org_id=ORG, org_slug="acme", groups=["engineering"], roles=["viewer"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
DEMO = bk.demo_books()
PERIOD = {"entity": DEMO.entity, "period": DEMO.period}


@pytest.fixture
def registry():
    return close_registry(ledger=MemoryLedger())


def tools_of(registry, principal):
    return {t.name: t for t in as_langchain_tools(registry, principal, thread_id="lc-1")}


def test_every_registry_tool_is_adapted_with_its_schema(registry):
    tools = tools_of(registry, ALICE)
    assert sorted(tools) == registry.names()
    for name, tool in tools.items():
        spec = registry.get(name).spec
        assert tool.args_schema == spec.input_schema and spec.description in tool.description


async def test_read_tool_goes_through_run_tool_and_is_audited(registry, offline):
    result = await tools_of(registry, ALICE)["bank_reconciliation"].ainvoke(PERIOD)
    assert result["ok"] is True and result["output"]["unexplained_cents"] == 0
    kinds = [(kind, p["tool"], p["ok"]) for kind, _, p, _ in offline if kind == "tool.call"]
    assert kinds == [("tool.call", "bank_reconciliation", True)]
    assert {thread for *_, thread in offline} == {"lc-1"}


async def test_denied_principal_gets_a_refusal_not_an_exception(registry, offline):
    result = await tools_of(registry, BOB)["bank_reconciliation"].ainvoke(PERIOD)
    assert result["ok"] is False and result["error"] == "forbidden"
    assert [p["allow"] for kind, _, p, _ in offline if kind == "policy.decision"] == [False]


async def test_write_tool_stops_at_the_approval_gate(registry, offline):
    ledger = MemoryLedger()
    registry = close_registry(ledger=ledger)
    result = await tools_of(registry, CAROL)["post_journal_entry"].ainvoke({"entry_id": "je_any"})
    assert result["ok"] is False and result["error"] == "approval_required"
    assert [p["error"] for kind, _, p, _ in offline if kind == "tool.call"] == ["approval_required"]
    assert await ledger.entries(CAROL, "t", DEMO.entity, DEMO.period) == []
