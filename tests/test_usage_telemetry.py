"""Usage and cost telemetry: every model call is counted per use case, leaves one audit row carrying the
organization, and never carries prompt or reply text."""

from __future__ import annotations

import asyncio
import contextvars
import json

import pytest
from close_helpers import ALICE, CAROL, ORG
from filing_helpers import _Facts, _Retriever
from finance_agents.close import service, versions, wiring
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry, demo_source
from finance_agents.config import settings
from finance_agents.contracts import ModelRole
from finance_agents.filing_assistant import service as chat
from finance_agents.filing_assistant import wiring as chat_wiring
from finance_agents.gateway import FakeGateway
from finance_agents.gateway.bedrock import BedrockGateway
from finance_agents.harness.registry import ToolRegistry
from finance_agents.harness.tools import CalculatorTool, CreateTicketTool, FactsSqlTool, SearchDocumentsTool
from finance_agents.interfaces import ModelCallFailed, ModelRefused
from finance_agents.observability import otel, usage
from langgraph.checkpoint.memory import MemorySaver
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from prometheus_client import REGISTRY

ROW_KEYS = {"use_case", "task", "model", "input_tokens", "output_tokens", "latency_ms", "outcome", "estimated"}


def rows(offline):
    return [(p, body) for kind, p, body, _ in offline if kind == "model.call"]


def calls(use_case: str, task: str, outcome: str = "ok") -> float:
    labels = {"use_case": use_case, "task": task, "model": "offline-stub", "outcome": outcome}
    return REGISTRY.get_sample_value("model_calls_total", labels) or 0.0


@pytest.fixture(autouse=True)
def reset_graphs():
    yield
    wiring.configure()
    chat_wiring.configure()


async def test_a_close_records_exactly_the_calls_the_analyst_made(offline):
    before = calls("close", "generate"), calls("close", "verify")
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=demo_source, ledger=MemoryLedger()),
        checkpointer=MemorySaver(),
        books=demo_source,
    )
    out = await service.start_close(ALICE, "acme-us", "2026-11", "t-usage-close")
    explained = len(out["package"]["commentary"])  # one flagged variance in the demo month
    assert explained == 1
    made = rows(offline)
    # The Analyst drafts then verifies each explanation; the deterministic agents make no model call.
    assert [b["task"] for _, b in made] == ["generate", "verify"] * explained
    assert {b["use_case"] for _, b in made} == {"close"}
    assert {p.org_id for p, _ in made} == {ORG}
    assert all(b["estimated"] and b["outcome"] == "ok" and b["model"] == "offline-stub" for _, b in made)
    assert (calls("close", "generate"), calls("close", "verify")) == (before[0] + explained, before[1] + explained)
    assert all("cost_usd" not in b for _, b in made)  # no price is set, so no cost is invented


async def test_a_close_run_tags_its_model_calls_with_the_release_it_was_assigned(offline):
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=demo_source, ledger=MemoryLedger()),
        checkpointer=MemorySaver(),
        books=demo_source,
    )
    versions.configure(versions.Rollout(pins={str(ORG): "v2"}), lambda: {"v1", "v2"})
    try:
        await service.start_close(ALICE, "acme-us", "2026-11", "t-usage-release")
    finally:
        versions.configure()
    made = rows(offline)
    assert made and {(b["release_version"], b["release_cohort"]) for _, b in made} == {("v2", "challenger")}
    usage.begin("close", ALICE, "t-usage-none")  # a run with no release: no field, not an empty one
    await usage.record_call("generate", "offline-stub")
    assert "release_version" not in rows(offline)[-1][1]


async def test_a_chat_turn_records_under_chat(offline):
    registry = ToolRegistry(
        [SearchDocumentsTool(_Retriever()), FactsSqlTool(_Facts()), CalculatorTool(), CreateTicketTool()]
    )
    chat_wiring.configure(gateway=FakeGateway(), registry=registry, checkpointer=MemorySaver())
    question = "What did AAPL say about net sales in 2023?"
    await chat.run_turn(ALICE, question, "t-usage-chat")
    made = rows(offline)
    # The answered turn passes the Judge, so verify is recorded too (a turn with no evidence never calls a model).
    assert [b["task"] for _, b in made] == ["understand", "plan", "generate", "verify"]
    assert {b["use_case"] for _, b in made} == {"chat"}
    assert {p.org_id for p, _ in made} == {ORG}
    # No prompt or reply text anywhere: only the fixed keys, and the question is in none of them.
    assert all(set(b) == ROW_KEYS for _, b in made)
    assert "net sales" not in json.dumps([b for _, b in made])
    labels = {
        v for m in REGISTRY.collect() if m.name.startswith("model_") for s in m.samples for v in s.labels.values()
    }
    assert not any("net sales" in v or "AAPL" in v for v in labels)


async def test_a_call_outside_any_run_is_recorded_as_unknown(offline):
    before = calls("unknown", "understand")
    await asyncio.create_task(FakeGateway().understand("hello"), context=contextvars.Context())
    [(principal, body)] = rows(offline)
    assert principal is None and body["use_case"] == "unknown"
    assert calls("unknown", "understand") == before + 1


class _Converse:
    def __init__(self, response=None, error=None):
        self.response, self.error = response, error

    def converse(self, **kwargs):
        if self.error:
            raise self.error
        return self.response


def _reply(stop="end_turn"):
    return {
        "stopReason": stop,
        "output": {"message": {"content": [{"text": "ok"}]}},
        "usage": {"inputTokens": 11, "outputTokens": 7},
    }


async def test_bedrock_records_the_tokens_the_provider_reports(offline):
    usage.begin("close", CAROL, "t")
    await BedrockGateway(client=_Converse(_reply())).complete(
        ModelRole.generate, "s", [{"role": "user", "content": "x"}]
    )
    [(principal, body)] = rows(offline)
    assert principal is CAROL
    assert (body["input_tokens"], body["output_tokens"], body["estimated"], body["outcome"]) == (11, 7, False, "ok")
    assert body["model"] == settings.bedrock_generation_model


async def test_bedrock_failures_and_refusals_are_counted_with_their_outcome(offline):
    usage.begin("chat", ALICE, "t")
    verify_args = (ModelRole.verify, "s", [{"role": "user", "content": "x"}])
    with pytest.raises(ModelRefused):
        await BedrockGateway(client=_Converse(_reply("guardrail_intervened"))).complete(*verify_args)
    with pytest.raises(ModelCallFailed):
        await BedrockGateway(client=_Converse(error=RuntimeError("down"))).complete(*verify_args)
    assert [(b["outcome"], b["output_tokens"]) for _, b in rows(offline)] == [("refused", 7), ("error", 0)]


async def test_cost_is_tokens_times_price_and_absent_when_unset(offline, monkeypatch):
    await usage.record_call("generate", "m", 2_000_000, 500_000)
    monkeypatch.setattr(
        settings, "model_price_usd_per_million_tokens", {"m": {"input": 2.0, "output": 4.0}}
    )  # test figures
    await usage.record_call("generate", "m", 2_000_000, 500_000)
    first, second = (b for _, b in rows(offline))
    assert "cost_usd" not in first
    assert second["cost_usd"] == 6.0


async def test_a_call_leaves_an_llm_span_with_its_token_counts(offline, monkeypatch):
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(otel, "_provider", provider)
    await usage.record_call("verify", "m", 3, 5, 10, estimated=True)
    [span] = exporter.get_finished_spans()
    assert span.attributes["openinference.span.kind"] == "LLM"
    assert (span.attributes["llm.token_count.prompt"], span.attributes["llm.token_count.completion"]) == (3, 5)
    assert span.attributes["usage.estimated"] is True and span.attributes["usage.use_case"] == "unknown"
