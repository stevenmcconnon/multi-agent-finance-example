"""MonthEndCloseWorkflow in Temporal's time-skipping test server: the multi-day wait runs in milliseconds.

The test server is a downloaded binary; the module skips when it cannot be started (offline, no cache).
"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

import pytest
from finance_agents.close import graph, service, wiring
from finance_agents.close import workflow as wf
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry, demo_source
from finance_agents.contracts import Principal
from finance_agents.gateway import FakeGateway
from finance_agents.observability import otel
from langgraph.checkpoint.memory import MemorySaver
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from prometheus_client import REGISTRY
from temporalio.client import WorkflowFailureError
from temporalio.contrib.opentelemetry import TracingInterceptor
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
BOB = Principal(user_id="bob", org_id=ORG, org_slug="acme", groups=["engineering"], roles=["viewer"])
DANA = Principal(user_id="dana", org_id=ORG, org_slug="acme", groups=["finance"], roles=["admin"])
ENTITY, PERIOD = "acme-us", "2026-11"


@pytest.fixture(autouse=True)
def books(monkeypatch):
    ledger = MemoryLedger()
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=demo_source, ledger=ledger),
        checkpointer=MemorySaver(),
        books=demo_source,
    )
    monkeypatch.setattr(wf, "DIRECTORY", {"alice": ALICE, "bob": BOB, "carol": CAROL, "dana": DANA})
    yield ledger
    wiring.configure()


async def started_env(interceptors):
    try:
        return await WorkflowEnvironment.start_time_skipping(interceptors=interceptors)
    except Exception as exc:  # no network to fetch the test server binary
        pytest.skip(f"Temporal test server unavailable: {exc}")


@pytest.fixture
async def env():
    async with await started_env([wf.tracing_interceptor()]) as e:
        yield e


def sample(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


def inp(preparer: str = "alice", **kw) -> wf.CloseInput:
    return wf.CloseInput(entity=ENTITY, period=PERIOD, preparer_id=preparer, org_id=str(ORG), **kw)


def worker(env):
    return Worker(env.client, task_queue=wf.TASK_QUEUE, workflows=wf.WORKFLOWS, activities=wf.ACTIVITIES)


async def entry_ids(handle) -> list[str]:
    return [e["id"] for e in (await service.status(CAROL, handle.id))["package"]["entries"]]


async def test_approval_closes_the_period(env, books):
    async with worker(env):
        handle = await wf.start(env.client, inp())
        await env.sleep(1)
        assert await handle.query(wf.MonthEndCloseWorkflow.status) == "awaiting_approval"
        ids = await entry_ids(handle)
        assert ids
        await handle.signal(wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("carol", approved=ids))
        out = await handle.result()
        assert await handle.query(wf.MonthEndCloseWorkflow.status) == "closed"  # a closed run is replayed by a worker
    assert out["status"] == "closed"
    assert {e.status for e in await books.entries(CAROL, "t", ENTITY, PERIOD)} == {"posted"}


async def test_silence_escalates_then_a_late_approval_still_closes(env):
    async with worker(env):
        escalated, waited = sample("close_escalations_total", final="false"), sample("close_approval_wait_seconds_sum")
        handle = await wf.start(env.client, inp(approval_timeout_seconds=3600))
        await env.sleep(timedelta(hours=1, minutes=1))
        assert await handle.query(wf.MonthEndCloseWorkflow.status) == "escalated_1"
        assert sample("close_escalations_total", final="false") == escalated + 1
        ids = await entry_ids(handle)
        await handle.signal(wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("carol", approved=ids))
        assert (await handle.result())["status"] == "closed"
    # the wait is workflow time (over an hour here); this machine's clock saw milliseconds
    assert sample("close_approval_wait_seconds_sum") - waited >= 3600


async def test_no_answer_after_the_last_escalation_expires(env):
    async with worker(env):
        handle = await wf.start(env.client, inp(approval_timeout_seconds=60, max_escalations=1))
        out = await handle.result()
    assert out == {"status": "expired", "escalations": 2}


async def test_preparer_cannot_approve_own_entries_and_the_approval_stays_pending(env, books):
    async with worker(env):
        handle = await wf.start(env.client, inp(preparer="carol"))
        await env.sleep(1)
        ids = await entry_ids(handle)
        await handle.signal(wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("carol", approved=ids))
        await env.sleep(1)
        assert await handle.query(wf.MonthEndCloseWorkflow.status) == "approval_refused"
        assert {e.status for e in await books.entries(CAROL, "t", ENTITY, PERIOD)} == {"draft"}
        await handle.signal(wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("dana", approved=ids))
        assert (await handle.result())["status"] == "closed"


async def test_a_viewer_who_rejects_everything_is_refused_and_the_controller_still_closes(env, books):
    async with worker(env):
        handle = await wf.start(env.client, inp())
        await env.sleep(1)
        ids = await entry_ids(handle)
        await handle.signal(wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("bob", rejected={i: "no" for i in ids}))
        await env.sleep(1)
        assert await handle.query(wf.MonthEndCloseWorkflow.status) == "approval_refused"
        await handle.signal(wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("carol", approved=ids))
        assert (await handle.result())["status"] == "closed"
    assert {e.status for e in await books.entries(CAROL, "t", ENTITY, PERIOD)} == {"posted"}


async def test_a_partial_approval_is_refused_and_the_whole_package_still_closes(env, books):
    async with worker(env):
        handle = await wf.start(env.client, inp())
        await env.sleep(1)
        ids = await entry_ids(handle)
        await handle.signal(wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("carol", approved=ids[:1]))
        await env.sleep(1)
        assert await handle.query(wf.MonthEndCloseWorkflow.status) == "approval_refused"
        assert {e.status for e in await books.entries(CAROL, "t", ENTITY, PERIOD)} == {"draft"}
        await handle.signal(wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("carol", approved=ids))
        assert (await handle.result())["status"] == "closed"


async def test_unknown_approver_is_refused_and_the_approval_stays_pending(env):
    async with worker(env):
        handle = await wf.start(env.client, inp())
        await env.sleep(1)
        ids = await entry_ids(handle)
        await handle.signal(wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("mallory", approved=ids))
        await env.sleep(1)
        assert await handle.query(wf.MonthEndCloseWorkflow.status) == "approval_refused"
        await handle.signal(wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("carol", approved=ids))
        assert (await handle.result())["status"] == "closed"


async def test_second_start_for_the_same_period_is_rejected(env):
    async with worker(env):
        handle = await wf.start(env.client, inp())
        with pytest.raises((WorkflowAlreadyStartedError, WorkflowFailureError)):
            await wf.start(env.client, inp())
        await handle.terminate()
    assert handle.id == f"close-{ORG}-{ENTITY}-{PERIOD}"


async def test_a_refused_start_does_not_hold_the_period(env, books):
    async with worker(env):
        refused = await wf.start(env.client, inp(preparer="bob"))  # a viewer: the prepare activity ends `failed`
        with pytest.raises(WorkflowFailureError):
            await refused.result()
        handle = await wf.start(env.client, inp())  # ALLOW_DUPLICATE_FAILED_ONLY: allowed because the workflow failed
        await env.sleep(1)
        assert await handle.query(wf.MonthEndCloseWorkflow.status) == "awaiting_approval"
        await handle.signal(
            wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("carol", approved=await entry_ids(handle))
        )
        assert (await handle.result())["status"] == "closed"


async def test_a_post_that_dies_midway_resumes_on_retry_and_closes(env, books, monkeypatch, offline):
    real, calls = graph.run_tool, {"posts": 0}

    async def flaky(principal, call, thread, registry, **kw):
        if call.tool == "post_journal_entry":
            calls["posts"] += 1
            if calls["posts"] == 2:  # outside run_tool's own try: the node dies with the second entry unposted
                raise ConnectionResetError("database blip")
        return await real(principal, call, thread, registry, **kw)

    monkeypatch.setattr(graph, "run_tool", flaky)
    async with worker(env):
        handle = await wf.start(env.client, inp())
        await env.sleep(1)
        ids = await entry_ids(handle)
        await handle.signal(wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("carol", approved=ids))
        out = await handle.result()
    assert out["status"] == "closed"
    assert {e.status for e in await books.entries(CAROL, "t", ENTITY, PERIOD)} == {"posted"}


async def test_an_approver_from_another_organization_is_refused(env, books, monkeypatch):
    stranger = Principal(user_id="carol", org_id=UUID(int=2), org_slug="globex", groups=[], roles=["admin"])
    monkeypatch.setattr(wf, "DIRECTORY", {**wf.DIRECTORY, "carol": stranger})
    async with worker(env):
        handle = await wf.start(env.client, inp(preparer="alice"))
        await env.sleep(1)
        ids = await entry_ids(handle)
        await handle.signal(wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("carol", approved=ids))
        await env.sleep(1)
        assert await handle.query(wf.MonthEndCloseWorkflow.status) == "approval_refused"
        await handle.terminate()
    assert {e.status for e in await books.entries(ALICE, "t", ENTITY, PERIOD)} == {"draft"}


async def test_a_workflow_with_no_recorded_state_fails_instead_of_reporting_unknown(env):
    async with worker(env):
        handle = await wf.start(env.client, inp())
        await env.sleep(1)
        ids = await entry_ids(handle)
        wiring.configure(
            gateway=FakeGateway(), checkpointer=MemorySaver()
        )  # a restarted worker: the checkpoint is gone
        await handle.signal(wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("carol", approved=ids))
        with pytest.raises(WorkflowFailureError):
            await handle.result()


async def test_one_trace_covers_the_workflow_its_activities_and_the_graph(monkeypatch):
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")  # the provider reads it when built
    exporter, provider = InMemorySpanExporter(), TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(otel, "_provider", provider)
    async with await started_env([TracingInterceptor(otel.get_tracer("temporalio"))]) as e:
        async with worker(e):
            handle = await wf.start(e.client, inp())
            await e.sleep(1)
            await handle.signal(
                wf.MonthEndCloseWorkflow.approve, wf.ApprovalSignal("carol", approved=await entry_ids(handle))
            )
            out = await handle.result()
    spans = {s.name: s for s in exporter.get_finished_spans()}
    names = sorted(spans)
    start = next(s for n, s in spans.items() if n.startswith("StartWorkflow"))
    assert {"close.prepare", "close.decide"} <= set(names), names
    # the activities' graph spans sit in the workflow's trace, and the report names it
    assert spans["close.prepare"].context.trace_id == start.context.trace_id == int(out["trace_id"], 16)
    assert spans["close.decide"].context.trace_id == start.context.trace_id
    assert spans["close.decide"].links[0].context.span_id == spans["close.prepare"].context.span_id
