"""The event worker: start-once decisions, retry, dead-letter, refusals, shutdown, metrics and audit rows."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

import asyncio
import json
from uuid import uuid4

import pytest
from events_helpers import ALICE, BOB, CAROL, ENTITY, MAX, ORG, PERIOD, THREAD, Rig, books, event, sample
from finance_agents.close import service
from finance_agents.close import workflow as wf
from finance_agents.events import metrics
from finance_agents.events.envelope import publish
from finance_agents.harness.runner import TransientError
from finance_agents.observability import otel
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter


async def test_a_good_event_starts_the_close_once_under_the_deterministic_thread():
    rig = Rig()
    rig.send(event())
    await rig.pump()
    assert rig.starts == [THREAD]
    assert (await service.status(ALICE, THREAD))["status"] == "awaiting_approval"
    assert rig.q.depth() == 0 and rig.reasons() == [("started", "none")]


async def test_the_same_event_delivered_twice_starts_nothing_new():
    rig = Rig()
    ev = event()
    rig.send(ev)
    await rig.pump()
    rig.send(ev)  # an at-least-once redelivery carries the same event id
    await rig.pump()
    assert rig.starts == [THREAD] and rig.reasons() == [("started", "none"), ("duplicate", "none")]


async def test_a_different_event_for_the_same_period_is_a_duplicate_too():
    rig = Rig()
    rig.send(event())
    rig.send(event())  # another producer, same org+entity+period, new event id
    await rig.pump()
    assert rig.starts == [THREAD] and sorted(rig.reasons()) == [("duplicate", "none"), ("started", "none")]


async def test_a_crash_after_the_start_but_before_the_ack_is_not_a_second_start():
    rig = Rig()
    await service.start_close(ALICE, ENTITY, PERIOD, THREAD)  # the first delivery got this far, then the worker died
    rig.send(event())
    await rig.pump()
    assert rig.starts == [] and rig.reasons() == [("duplicate", "none")]


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ("{not json", "invalid_envelope"),
        (json.dumps({**json.loads(event().model_dump_json()), "schema_version": 9}), "unknown_schema_version"),
    ],
)
async def test_poison_is_returned_at_once_and_the_queue_dead_letters_it_after_max_receives(body, reason):
    rig = Rig()
    rig.send(body)
    before = sample("close_events_total", outcome="dead_lettered", reason=reason)
    for _ in range(MAX):
        await rig.pump()
    assert rig.q.depth() == 1 and rig.dlq.depth() == 0  # the worker never deletes it
    assert rig.reasons() == [("retried", reason)] * (MAX - 1) + [("dead_lettered", reason)]  # the last receive knows
    await rig.pump()  # the queue's own redrive moves it on the next receive
    assert rig.q.depth() == 0 and rig.dlq.depth() == 1 and rig.starts == []
    assert sample("close_events_total", outcome="dead_lettered", reason=reason) == before + 1
    assert body not in " ".join(r.detail for r in rig.worker.log)  # the reason is recorded, the payload is not


async def test_a_transient_failure_is_returned_with_backoff_and_then_succeeds():
    rig = Rig()
    rig.fail = [TransientError("ledger unreachable"), TransientError("ledger unreachable")]
    rig.send(event())
    (m,) = rig.q.receive()
    await rig.worker.handle(m)
    assert rig.q.receive() == []  # invisible for the backoff
    rig.clock.now += 10  # backoff_base * 2**0
    (m,) = rig.q.receive()
    await rig.worker.handle(m)
    rig.clock.now += 19
    assert rig.q.receive() == []  # backoff_base * 2**1 = 20: doubled
    rig.clock.now += 1
    (m,) = rig.q.receive()
    await rig.worker.handle(m)
    assert rig.reasons() == [("retried", "transient"), ("retried", "transient"), ("started", "none")]
    assert rig.q.depth() == 0


async def test_a_failure_that_never_clears_ends_in_the_dead_letter_queue_not_a_loop():
    rig = Rig()
    rig.fail = [TransientError("down")] * 50
    rig.send(event())
    for _ in range(MAX + 1):
        await rig.pump()
    assert rig.dlq.depth() == 1 and len(rig.starts) == MAX
    assert rig.reasons()[-1] == ("dead_lettered", "transient")


async def test_an_unexpected_error_is_retried_like_a_transient_one_under_its_own_reason():
    rig = Rig()
    rig.fail = [RuntimeError("bug")]
    rig.send(event())
    await rig.pump()
    await rig.pump()
    assert rig.reasons() == [("retried", "internal"), ("started", "none")]


async def test_a_viewer_is_refused_acked_and_leaves_no_thread_behind():
    rig = Rig()
    rig.send(event(requested_by="bob"))
    await rig.pump()
    assert rig.reasons() == [("refused", "not_permitted")]
    assert rig.q.depth() == 0 and rig.dlq.depth() == 0 and rig.starts == []  # an answer, not a failure
    assert (await service.status(ALICE, THREAD))["status"] == "unknown"  # a refused start must not poison the period
    rig.send(event())  # the analyst's own event then runs
    await rig.pump()
    assert rig.starts == [THREAD]


async def test_an_unknown_or_revoked_user_does_not_run(monkeypatch):
    rig = Rig()
    rig.send(event(requested_by="mallory"))
    rig.send(event(org_id=uuid4()))  # alice is not in that organization
    rig.send(event())
    monkeypatch.setattr(wf, "DIRECTORY", {"bob": BOB, "carol": CAROL})  # alice is revoked after the event was sent
    await rig.pump()
    assert rig.reasons() == [("refused", "unknown_principal")] * 3
    assert rig.starts == [] and rig.q.depth() == 0 and rig.dlq.depth() == 0


async def test_a_period_that_is_already_closed_is_refused_not_restarted():
    rig = Rig()
    await service.start_close(ALICE, ENTITY, PERIOD, THREAD)
    ids = [e["id"] for e in (await service.status(CAROL, THREAD))["package"]["entries"]]
    assert (await service.decide(CAROL, THREAD, ids))["status"] == "closed"
    rig.send(event())
    await rig.pump()
    assert rig.reasons() == [("refused", "period_closed")] and rig.starts == [] and rig.dlq.depth() == 0


async def test_a_handler_that_overruns_its_timeout_is_returned_not_lost():
    async def slow(*_a):
        await asyncio.sleep(5)

    rig = Rig(handler_timeout=0.01)
    rig.worker.start = slow
    rig.send(event())
    await rig.pump()
    assert rig.reasons() == [("retried", "transient")] and rig.q.depth() == 1


async def test_shutdown_finishes_the_message_in_flight_and_returns_the_rest():
    rig = Rig()
    stop = asyncio.Event()
    for ev in (event(period="2026-09"), event(period="2026-10"), event(period="2026-11")):
        rig.send(ev)

    async def start_then_stop(who, entity, period, thread_id):
        stop.set()  # SIGTERM arrives while the first close is running
        return await service.start_close(who, entity, period, thread_id)

    rig.worker.start = start_then_stop
    await rig.worker.run(stop)
    assert [r.outcome for r in rig.worker.log] == ["started"]  # the one in flight was finished and acked
    assert rig.q.depth() == 2  # the other two are still there ...
    assert len(rig.q.receive()) == 2  # ... and visible at once, not after a visibility timeout


async def test_run_until_idle_waits_out_a_backoff_without_a_real_sleep():
    rig = Rig()
    rig.fail = [TransientError("down")]
    rig.send(event())

    async def pass_time(seconds: float) -> None:
        rig.clock.now += seconds

    await rig.worker.run(asyncio.Event(), until_idle=True, sleep=pass_time)
    assert rig.reasons() == [("retried", "transient"), ("started", "none")]


async def test_redrive_after_a_fix_runs_the_dead_lettered_event_and_reports_the_count():
    rig = Rig()
    rig.fail = [TransientError("down")] * MAX
    rig.send(event())
    for _ in range(MAX + 1):
        await rig.pump()
    assert rig.dlq.depth() == 1
    assert rig.dlq.redrive() == 1  # the ledger was fixed; now the message goes back
    await rig.pump()
    assert rig.reasons()[-1] == ("started", "none") and rig.dlq.depth() == 0


async def test_counters_are_bounded_by_outcome_and_reason():
    rig = Rig()
    started = sample("close_events_total", outcome="started", reason="none")
    duplicate = sample("close_events_total", outcome="duplicate", reason="none")
    received = sample("close_events_received_total")
    ev = event()
    rig.send(ev)
    rig.send(ev)
    await rig.pump()
    assert sample("close_events_received_total") == received + 2
    assert sample("close_events_total", outcome="started", reason="none") == started + 1
    assert sample("close_events_total", outcome="duplicate", reason="none") == duplicate + 1
    with pytest.raises(ValueError):
        metrics.observe("started", "some free text that would be a new time series")


async def test_queue_gauges_report_depth_and_the_age_of_the_oldest_message():
    rig = Rig()
    rig.send("{bad")
    rig.clock.now += 42
    rig.worker.publish_gauges()
    assert sample("close_events_queue_depth", queue="main") == 1
    assert sample("close_events_oldest_message_age_seconds", queue="main") == 42
    assert sample("close_events_queue_depth", queue="dead_letter") == 0


async def test_the_closes_trace_links_to_the_event_that_started_it(monkeypatch):
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(otel, "_provider", provider)
    rig = Rig()
    with provider.get_tracer("producer").start_as_current_span("producer.publish") as producer:
        publish(rig.q, event())
    await rig.pump()
    spans = {s.name: s for s in exporter.get_finished_spans()}
    handle, prepare = spans["close.event.handle"], spans["close.prepare"]
    assert [link.context.span_id for link in handle.links] == [producer.get_span_context().span_id]
    assert prepare.parent is not None and prepare.parent.span_id == handle.context.span_id
    assert handle.attributes["close.thread_id"] == THREAD


async def test_a_redelivery_after_the_period_closed_is_a_duplicate_not_a_refusal():
    rig = Rig()
    ev = event()
    rig.send(ev)
    await rig.pump()
    ids = [e["id"] for e in (await service.status(CAROL, THREAD))["package"]["entries"]]
    await service.decide(CAROL, THREAD, ids)
    rig.send(ev)  # the first ack was lost; the same event id arrives again, now for a closed period
    await rig.pump()
    assert rig.reasons() == [("started", "none"), ("duplicate", "none")]


async def test_each_refusal_and_dead_letter_writes_one_event_audit_row(offline):
    rig = Rig()
    rig.send(event(requested_by="bob"))  # refused
    rig.send(event(requested_by="mallory"))  # refused
    await rig.pump()
    rows = [(p, t) for kind, _, p, t in offline if kind == "event"]
    assert [r["reason"] for r, _ in rows] == ["not_permitted", "unknown_principal"]
    assert all(r["outcome"] == "refused" and r["org_id"] == str(ORG) and r["receive_count"] == 1 for r, _ in rows)
    assert {t for _, t in rows} == {THREAD}
    assert all(
        set(r) == {"message_id", "event_id", "outcome", "reason", "receive_count", "detail", "org_id"} for r, _ in rows
    )
    rig.fail = [TransientError("down")] * 50
    rig.send(event(event_id=uuid4()))
    for _ in range(MAX + 1):
        await rig.pump()
    outcomes = [p["outcome"] for kind, _, p, _ in offline if kind == "event"]
    assert outcomes == ["refused", "refused", "dead_lettered"]  # the two retries wrote nothing
    poison = Rig()
    poison.send("{not json")
    for _ in range(MAX):
        await poison.pump()
    last = [p for kind, _, p, _ in offline if kind == "event"][-1]
    assert last["outcome"] == "dead_lettered" and last["reason"] == "invalid_envelope" and last["org_id"] is None


async def test_started_and_duplicate_events_write_no_event_audit_row(offline):
    rig = Rig()
    ev = event()
    rig.send(ev)
    rig.send(ev)
    await rig.pump()
    assert rig.reasons() == [("started", "none"), ("duplicate", "none")]
    assert not [1 for kind, *_ in offline if kind == "event"]


def test_event_series_are_on_the_default_registry_the_metrics_routes_serve():
    from fastapi.testclient import TestClient
    from finance_agents.a2a.app import build_app

    metrics.observe("refused", "not_permitted")
    text = TestClient(build_app()).get("/metrics").text  # the same registry the chat API's /metrics serves
    assert 'close_events_total{outcome="refused",reason="not_permitted"}' in text
