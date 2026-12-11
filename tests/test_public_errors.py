"""An unexpected failure reaches a client as a stable code and a fixed message; the detail stays in the log and audit.

Sentinel text stands for an internal host, a connection string or a provider message. It must never appear in a
stream event, a ToolResult a client renders, an answer or a close report, while the audit row and the log keep it.
"""

from __future__ import annotations

import json
import logging
from uuid import UUID, uuid4

import pytest
from finance_agents.authz import audit
from finance_agents.close import service, tools, wiring
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry, demo_source
from finance_agents.contracts import Chunk, Principal, RetrievalResult, ToolCall
from finance_agents.filing_assistant import wiring as filing_wiring
from finance_agents.filing_assistant.service import stream_turn
from finance_agents.gateway import FakeGateway
from finance_agents.harness import runner
from finance_agents.harness.errors import PUBLIC_MESSAGES, TransientError, public_code
from finance_agents.harness.registry import ToolRegistry
from finance_agents.harness.runner import run_tool
from finance_agents.harness.tools import CalculatorTool, CreateTicketTool, FactsSqlTool, SearchDocumentsTool
from finance_agents.interfaces import ModelCallFailed
from langgraph.checkpoint.memory import MemorySaver

SENTINEL = "SENTINEL-internal-host.example:5432 secret"
ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])


@pytest.fixture
def audited(monkeypatch):
    rows = []

    async def sink(kind, principal, payload, thread_id):
        rows.append((kind, payload))

    monkeypatch.setattr(audit, "AUDIT_SINK", sink)
    monkeypatch.setattr(runner, "IDEMPOTENCY", {})
    runner._breakers.clear()
    yield rows
    filing_wiring.configure()
    wiring.configure()


class _Boom:
    """A facts tool whose backing store fails with the sentinel in its message."""

    spec = FactsSqlTool(None).spec

    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    async def run(self, principal, call):
        raise self.exc


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (RuntimeError(SENTINEL), "tool_failed"),
        (TransientError(SENTINEL), "tool_unavailable"),
        (ConnectionError(SENTINEL), "tool_unavailable"),
        (TimeoutError(SENTINEL), "tool_timeout"),
        (ModelCallFailed(SENTINEL, "AccessDeniedException"), "model_call_failed"),
    ],
)
def test_public_code_by_exception_type(exc, code):
    assert public_code(exc) == code and code in PUBLIC_MESSAGES
    assert SENTINEL not in PUBLIC_MESSAGES[code]


async def test_a_tool_exception_is_a_code_for_the_caller_and_detail_for_log_and_audit(audited, caplog):
    caplog.set_level(logging.WARNING)
    registry = ToolRegistry([_Boom(RuntimeError(SENTINEL))])
    res = await run_tool(ALICE, ToolCall(tool="facts_sql", arguments={}), "t1", registry)
    assert res.ok is False and res.error == "tool_failed"
    assert SENTINEL not in json.dumps(res.model_dump(mode="json"))
    (_, payload) = next(r for r in audited if r[0] == "tool.call")
    assert payload["error"] == "tool_failed" and SENTINEL in payload["detail"] and "RuntimeError" in payload["detail"]
    assert SENTINEL in caplog.text


async def test_a_transient_failure_is_still_retried_before_it_becomes_a_code(audited):
    tool = _Boom(TransientError(SENTINEL))
    calls = 0
    real = tool.run

    async def counting(principal, call):
        nonlocal calls
        calls += 1
        return await real(principal, call)

    tool.run = counting  # type: ignore[method-assign]
    res = await run_tool(ALICE, ToolCall(tool="facts_sql", arguments={}), "t1", ToolRegistry([tool]))
    assert res.error == "tool_unavailable" and calls == 3


async def test_a_business_refusal_code_flows_through_unchanged(audited):
    registry = close_registry(books=demo_source, ledger=MemoryLedger())
    res = await run_tool(
        ALICE,
        ToolCall(tool="bank_reconciliation", arguments={"entity": "nowhere", "period": "2026-11"}),
        "t1",
        registry,
    )
    assert res.error in {"books_not_found", "forbidden"}


class _Retriever:
    async def retrieve(self, req):
        chunk = Chunk(
            id=uuid4(),
            document_id=uuid4(),
            org_id=ORG,
            ordinal=0,
            section="Item 7",
            title="AAPL 10-K 2023",
            uri="https://www.sec.gov/x",
            version="1",
            score=0.9,
            content="Net sales rose 2 percent in fiscal 2023.",
        )
        return RetrievalResult(chunks=[chunk], candidate_count=1, acl_filtered=True, latency_ms=1)


def _filing(gateway, tool):
    filing_wiring.configure(
        gateway=gateway,
        registry=ToolRegistry([SearchDocumentsTool(_Retriever()), tool, CalculatorTool(), CreateTicketTool()]),
        checkpointer=MemorySaver(),
    )


async def test_the_filing_stream_never_carries_a_model_failure_message(audited, caplog):
    caplog.set_level(logging.ERROR)
    gateway = FakeGateway()

    async def down(role, system, messages, **kw):
        raise ModelCallFailed(f"Bedrock generate call failed (AccessDeniedException) for model us.x: {SENTINEL}", "x")

    gateway.complete = down  # type: ignore[method-assign]
    _filing(gateway, _Boom(RuntimeError(SENTINEL)))
    events = [e async for e in stream_turn(ALICE, "What did AAPL say about net sales?", "t-leak-model")]
    assert SENTINEL not in json.dumps([e.model_dump(mode="json") for e in events], default=str)
    assert events[-1].type == "error" and events[-1].data["code"] in {"model_call_failed", "turn_failed"}
    assert events[-1].data["message"] == PUBLIC_MESSAGES[events[-1].data["code"]]


async def test_the_filing_stream_and_answer_hide_a_failing_tool(audited, caplog):
    caplog.set_level(logging.WARNING)
    _filing(FakeGateway(), _Boom(RuntimeError(SENTINEL)))
    events = [e async for e in stream_turn(ALICE, "What was AAPL revenue in 2023?", "t-leak-tool")]
    assert SENTINEL not in json.dumps([e.model_dump(mode="json") for e in events], default=str)
    facts_event = next(e for e in events if e.type == "tool" and e.data["tool"] == "facts_sql")
    assert facts_event.data["error"] == "tool_failed"
    assert any(SENTINEL in p.get("detail", "") for k, p in audited if k == "tool.call")
    assert SENTINEL in caplog.text


async def test_the_close_report_names_the_failed_step_by_code_and_hides_the_detail(audited, monkeypatch, caplog):
    caplog.set_level(logging.WARNING)

    async def down(self, books):
        raise TransientError(f"ledger unreachable: ConnectTimeout('{SENTINEL}')")

    monkeypatch.setattr(tools.BankReconciliationTool, "_result", down)
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=demo_source, ledger=MemoryLedger()),
        checkpointer=MemorySaver(),
        books=demo_source,
    )
    out = await service.start_close(ALICE, "acme-us", "2026-11", "t-close-leak")
    assert out["status"] == "failed"
    assert out["report"]["errors"] == ["bank_reconciliation: tool_unavailable"]
    assert out["report"]["reason"].startswith("bank_reconciliation: tool_unavailable")
    assert SENTINEL not in json.dumps(out, default=str)
    assert any(SENTINEL in p.get("detail", "") for k, p in audited if k == "tool.call")
    assert SENTINEL in caplog.text
