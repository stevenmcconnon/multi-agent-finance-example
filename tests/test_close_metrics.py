"""Close metrics: the Prometheus counters and the approval-wait histogram move by exactly what a close did."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

from close_helpers import ALICE, CAROL, ENTITY, PERIOD, _changed, _LaxVerifier, reset_graph, setup
from close_observability_helpers import CARD, INJECTION, by_name, full_close, spans
from finance_agents.close import books as bk
from finance_agents.close import service, wiring
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry, demo_source
from langgraph.checkpoint.memory import MemorySaver
from prometheus_client import REGISTRY


def sample(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


async def test_one_demo_close_moves_the_counters_by_exactly_what_it_found():
    setup()
    closed, withheld, waits = (
        sample("close_runs_total", status="closed"),
        sample("close_explanations_withheld_total"),
        sample("close_approval_wait_seconds_count"),
    )
    before = findings_now()
    started, done = await full_close()
    assert sample("close_runs_total", status="closed") == closed + 1
    assert sample("close_explanations_withheld_total") == withheld
    assert sample("close_approval_wait_seconds_count") == waits + 1
    found: dict[tuple[str, str], int] = {}
    for f in done["report"]["findings"]:
        found[(f["kind"], f["treatment"])] = found.get((f["kind"], f["treatment"]), 0) + 1
    assert found  # the demo month has findings
    after = findings_now()
    assert {k: after[k] - before.get(k, 0) for k in after if after[k] != before.get(k, 0)} == found


def findings_now() -> dict[tuple[str, str], float]:
    return {
        (s.labels["kind"], s.labels["treatment"]): s.value
        for m in REGISTRY.collect()
        if m.name == "close_findings"
        for s in m.samples
        if s.name == "close_findings_total"
    }


async def test_a_workflow_measured_wait_is_what_the_histogram_records():
    setup()
    started = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    before = sample("close_approval_wait_seconds_sum")
    await service.decide(CAROL, "t1", [e["id"] for e in started["package"]["entries"]], waited_seconds=7200.0)
    assert sample("close_approval_wait_seconds_sum") == before + 7200.0


async def test_a_blocked_close_counts_as_blocked_once():
    setup(_changed(lambda b: setattr(b, "bank_opening_cents", b.bank_opening_cents + 5_000)))
    before = sample("close_runs_total", status="blocked")
    out = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    assert out["status"] == "blocked"
    assert sample("close_runs_total", status="blocked") == before + 1
    await service.start_close(ALICE, ENTITY, PERIOD, "t1")  # the retry of a finished start counts nothing
    assert sample("close_runs_total", status="blocked") == before + 1


async def test_a_withheld_explanation_is_counted_and_carried_to_the_span(spans):
    wiring.configure(
        gateway=_LaxVerifier(
            "Software expense rose $9,999.00 [1]."
        ),  # a figure the evidence lacks: the gate withholds it
        registry=close_registry(books=demo_source, ledger=MemoryLedger()),
        checkpointer=MemorySaver(),
        books=demo_source,
    )
    before = sample("close_explanations_withheld_total")
    await full_close()
    assert sample("close_explanations_withheld_total") == before + 1
    assert by_name(spans.get_finished_spans(), "close.decide").attributes["close.explanations_withheld"] == 1


async def test_guardrail_hits_are_counted_by_kind():
    def dirty(b: bk.Books) -> None:
        b.bank_lines.append(bk.CashLine(date="2026-11-29", amount_cents=-50_000, memo=INJECTION))  # type: ignore[arg-type]
        b.bank_lines.append(bk.CashLine(date="2026-11-28", amount_cents=-7_000, memo=f"Card {CARD}"))  # type: ignore[arg-type]

    setup(_changed(dirty))
    injected, redacted = (
        sample("close_guardrail_hits_total", kind="injection"),
        sample("close_guardrail_hits_total", kind="redaction"),
    )
    await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    assert sample("close_guardrail_hits_total", kind="injection") == injected + 1
    assert sample("close_guardrail_hits_total", kind="redaction") == redacted + 1
