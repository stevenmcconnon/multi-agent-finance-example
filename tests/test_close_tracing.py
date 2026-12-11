"""Close tracing: one trace per operation, every node and tool call a span, and no sensitive text in any span.

A provider scoped to each test keeps the spans in memory; conftest turns the SDK off for every other test."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

import json
import re

import pytest
from close_helpers import ALICE, ENTITY, PERIOD, _changed, reset_graph, setup
from close_observability_helpers import CARD, INJECTION, by_name, full_close, root_of, spans
from finance_agents.close import books as bk
from finance_agents.close import graph, service
from finance_agents.observability import otel
from openinference.instrumentation.langchain import LangChainInstrumentor
from opentelemetry.trace import SpanKind

NODES = {"bank", "subledger", "flux", "prepare", "review", "approve", "post", "report"}


# ---------- spans
async def test_one_close_is_a_prepare_trace_and_a_linked_decide_trace(spans, offline):
    setup()
    started, done = await full_close()
    finished = spans.get_finished_spans()
    prepare, decide = by_name(finished, "close.prepare"), by_name(finished, "close.decide")

    assert prepare.attributes["close.entity"] == ENTITY and prepare.attributes["user.id"] == "alice"
    assert decide.attributes["user.id"] == "carol" and decide.attributes["close.thread_id"] == "t1"
    assert prepare.attributes["close.status"] == "awaiting_approval" and prepare.attributes["close.entries"] == 3
    assert decide.attributes["close.status"] == "closed" and decide.attributes["close.explanations_withheld"] == 0
    assert prepare.attributes["close.findings.human"] >= 1
    # a link, not a parent: the decision is its own trace and points at the prepare span
    assert decide.parent is None and decide.context.trace_id != prepare.context.trace_id
    [link] = decide.links
    assert (link.context.trace_id, link.context.span_id) == (prepare.context.trace_id, prepare.context.span_id)
    assert started["trace_id"] == done["report"]["trace_id"] == f"{prepare.context.trace_id:032x}"

    # every graph node ran under its operation, and every guarded tool call is one TOOL span under its operation
    nodes: dict[str, set[str]] = {}
    for s in finished:
        if s.name in NODES:
            nodes.setdefault(s.name, set()).add(root_of(s, finished).name)
    assert set(nodes) == NODES
    prepared = {"bank", "subledger", "flux", "prepare", "review"}
    assert {n: nodes[n] for n in prepared} == {n: {"close.prepare"} for n in prepared}
    assert nodes["approve"] == {"close.prepare", "close.decide"}  # it asks, then re-runs from its top on resume
    assert nodes["post"] == nodes["report"] == {"close.decide"}
    tools = [s for s in finished if s.name.startswith("tool ")]
    audited = [e for e in offline if e[0] == "tool.call"]
    assert tools and len(tools) == len(audited)
    assert all(s.attributes["openinference.span.kind"] == "TOOL" and s.kind == SpanKind.INTERNAL for s in tools)
    assert {root_of(s, finished).name for s in tools} == {"close.prepare", "close.decide"}


async def test_no_span_holds_a_memo_a_card_number_or_a_token(spans):
    def dirty(b: bk.Books) -> None:
        b.bank_lines.append(bk.CashLine(date="2026-11-28", amount_cents=-7_000, memo=f"Card {CARD} {INJECTION}"))  # type: ignore[arg-type]

    setup(_changed(dirty))
    started, done = await full_close("dirty")
    memos = {e["memo"] for e in started["package"]["entries"]} | {"Bank fee", INJECTION, CARD}
    everything = json.dumps(
        [{k: str(v) for k, v in s.attributes.items()} for s in spans.get_finished_spans()]
        + [[{k: str(v) for k, v in e.attributes.items()} for e in s.events] for s in spans.get_finished_spans()]
    )
    assert any(s.name == "tool propose_journal_entry" for s in spans.get_finished_spans())  # its arguments hold a memo
    interrupts = [e for s in spans.get_finished_spans() for e in s.events if e.name == "exception"]
    assert interrupts and all(set(e.attributes) == {"exception.type"} for e in interrupts)  # the approval interrupt
    for memo in memos:
        assert memo not in everything
    assert not re.search(r"\d{4}[ -]?\d{4}[ -]?\d{4}[ -]?\d{4}", everything)
    assert "eyJ" not in everything and "Bearer" not in everything  # a JSON Web Token starts eyJ
    assert "$9,999" not in everything


async def test_no_span_holds_a_rejection_note(spans, monkeypatch, tmp_path):
    """The note is in the report (redacted) and in the checkpoint; never in a span attribute or event."""
    from close_helpers import CAROL
    from finance_agents.close import feedback

    monkeypatch.setattr(feedback, "FEEDBACK_FILE", tmp_path / "rejections.jsonl")
    setup()
    started = await service.start_close(ALICE, ENTITY, PERIOD, "rej")
    first, *rest = [e["id"] for e in started["package"]["entries"]]
    note = "Duplicate of the October bill, see thread with the vendor"
    done = await service.decide(CAROL, "rej", rest, {first: note})
    assert next(e for e in done["report"]["entries"] if e["id"] == first)["rejection_note"] == note
    finished = spans.get_finished_spans()
    everything = json.dumps(
        [{k: str(v) for k, v in s.attributes.items()} for s in finished]
        + [[{k: str(v) for k, v in e.attributes.items()} for e in s.events] for s in finished]
    )
    assert "Duplicate of the October bill" not in everything


async def test_a_retried_prepare_joins_the_first_attempts_trace(spans, monkeypatch):
    setup()
    flaky = {"left": 1}
    real = graph.Reviewer.check

    def check(self, state):
        if flaky["left"]:
            flaky["left"] -= 1
            raise RuntimeError("worker died")
        return real(self, state)

    monkeypatch.setattr(graph.Reviewer, "check", check)
    with pytest.raises(RuntimeError):
        await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    out = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    first, second = [s for s in spans.get_finished_spans() if s.name == "close.prepare"]
    assert first.context.trace_id == second.context.trace_id == int(out["trace_id"], 16)
    assert second.parent.span_id == first.context.span_id and second.attributes["close.resumed"] is True


def test_setup_tracing_is_idempotent_and_never_raises(monkeypatch):
    monkeypatch.setattr(otel, "_tracing_done", False)
    monkeypatch.setattr(otel, "_provider", None)
    otel.setup_tracing()
    first = otel._provider
    otel.setup_tracing()
    assert first is not None and otel._provider is first
    LangChainInstrumentor().uninstrument()
