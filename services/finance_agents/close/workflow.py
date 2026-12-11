"""The web route `/close` (api/routes/close.py) calls close/service.py directly and never invokes this workflow;
the intended integration point is those API handlers, which would `start()` this workflow and send the
`approve` signal instead.

Temporal: MonthEndCloseWorkflow(entity, period, preparer) owns the close calendar around the LangGraph close.

The graph (close/graph.py) reasons inside one step and holds the in-process approval interrupt. This workflow owns
what spans days: the wait for the approver, the escalation when nobody answers, and retries of each activity
(docs/adr/0010-temporal-owns-the-close-calendar.md).

  prepare activity -> start_close: reconcile, draft, review; stops at the approval interrupt
  wait for the `approve` signal; no answer within the timeout -> escalate activity, keep waiting;
      after MAX escalations -> escalate once more as final and finish `expired`
  decide activity -> service.decide: posts as the approver, closes the period when every entry posted

Workflow inputs hold ids only (user id and org id), never a token or a full claim set. Activity results hold the close
package and report (entries, accounts and amounts), so Temporal history is as sensitive as the books. Each activity
rebuilds the Principal when it runs, so an approver whose role was revoked while the workflow slept is refused at
approval time. A decision the graph refuses (close/service.py `DecisionRefused`: an approver without the admin role, the
preparer, a malformed or partial decision) is not retried and leaves the approval pending, as an unknown approver does.

In production: only an authenticated API door sends `approve`, setting `approver_id` from the verified token.
In this demo: the tests send any id, because no such door exists yet.

In production: the Principal comes from the identity provider's directory (Cognito groups and the roles table, as
    harness/identity.py reads them), and the graph checkpointer is AsyncPostgresSaver so any worker can resume.
In this demo: the three seeded identities in close/cli.py (`DIRECTORY`) and the graph's in-process MemorySaver (no
    worker calls `wiring.startup()`), because the close must run with the database down. Prepare and decide therefore
    need the same worker process.
"""

from __future__ import annotations

# ruff: noqa: PLR0402  the `from pkg import mod` form it wants re-executes mod inside the Temporal sandbox
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import UUID

from temporalio import activity, workflow
from temporalio.client import Client, WorkflowHandle
from temporalio.common import RetryPolicy, WorkflowIDReusePolicy
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    import structlog

    # full dotted imports: `from . import x` re-executes x inside the sandbox instead of passing it through
    import finance_agents.close.cli as cli
    import finance_agents.close.service as service
    from finance_agents.contracts import Principal
    from finance_agents.observability import metrics

log = structlog.get_logger(__name__)
TASK_QUEUE = "close"
RETRY = RetryPolicy(
    maximum_attempts=5,
    initial_interval=timedelta(seconds=5),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=5),
    non_retryable_error_types=["PermissionError", "LookupError", "UnknownPrincipal", "DecisionRefused"],
)
# shortcut: the seeded identities stand in for a directory lookup; replace `DIRECTORY` with the identity provider
# when the close runs against real users.
DIRECTORY: dict[str, Principal] = cli.PEOPLE


@dataclass
class CloseInput:
    entity: str
    period: str
    preparer_id: str
    org_id: str
    approval_timeout_seconds: int = 3 * 24 * 3600
    max_escalations: int = 2  # then the close finishes `expired` and a person starts it again


@dataclass
class ApprovalSignal:
    approver_id: str
    approved: list[str] = field(default_factory=list)
    rejected: dict[str, str] = field(default_factory=dict)


def workflow_id(org_id: str, entity: str, period: str) -> str:
    return f"close-{org_id}-{entity}-{period}"


async def start(client: Client, inp: CloseInput) -> WorkflowHandle[Any, Any]:
    """Raises WorkflowAlreadyStartedError for a period already running or finished; only a failed run may restart
    (a prepare that ends `failed`, say a refused caller, fails the workflow so the next caller is not locked out)."""
    return await client.start_workflow(
        MonthEndCloseWorkflow.run,
        inp,
        id=workflow_id(inp.org_id, inp.entity, inp.period),
        task_queue=TASK_QUEUE,
        id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
    )


def _principal(user_id: str, org_id: str) -> Principal:
    who = DIRECTORY.get(user_id)
    if who is None or who.org_id != UUID(org_id):
        raise ApplicationError(
            f"unknown principal {user_id} in org {org_id}", type="UnknownPrincipal", non_retryable=True
        )
    return who


# ---------- activities ----------
@activity.defn
async def prepare(inp: CloseInput) -> dict[str, Any]:
    """Run the graph to its approval interrupt (or to a terminal status). The thread id is the workflow id."""
    who = _principal(inp.preparer_id, inp.org_id)
    # checkpointer: the worker's in-process MemorySaver (no worker calls startup()); table in close/wiring.py
    # what a start does with a thread that already exists: the `start_close` state table in close/service.py
    return await service.start_close(who, inp.entity, inp.period, workflow_id(inp.org_id, inp.entity, inp.period))


@activity.defn
async def decide(inp: CloseInput, sig: ApprovalSignal, waited_seconds: float) -> dict[str, Any]:
    """Resume the graph as the approver, resolved NOW so a revoked role or removed user is refused.

    A retry is safe: entry ids are content hashes (close/tools.py) and the ledger returns an already posted entry
    unchanged (close/ledger.py `post`). If an earlier attempt finished the graph but died before replying, the
    interrupt is gone (LookupError) and the stored outcome is returned instead.
    """
    approver = _principal(sig.approver_id, inp.org_id)
    thread = workflow_id(inp.org_id, inp.entity, inp.period)
    try:
        return await service.decide(approver, thread, sig.approved, sig.rejected, waited_seconds=waited_seconds)
    except LookupError:
        return await service.status(approver, thread)


@activity.defn
async def escalate(inp: CloseInput, count: int, final: bool) -> None:
    """In production: page the controller (and their manager when `final`) through the on-call tool.
    In this demo: a structured log line, because no paging system exists here."""
    log.warning("close.escalation", entity=inp.entity, period=inp.period, count=count, final=final)
    metrics.ESCALATIONS.labels(str(final).lower()).inc()


# ---------- workflow ----------
@workflow.defn
class MonthEndCloseWorkflow:
    def __init__(self) -> None:
        self._stage = "starting"
        self._approvals: list[ApprovalSignal] = []

    @workflow.signal
    def approve(self, sig: ApprovalSignal) -> None:
        self._approvals.append(sig)

    @workflow.query
    def status(self) -> str:
        return self._stage

    @workflow.run
    async def run(self, inp: CloseInput) -> dict[str, Any]:
        out = await workflow.execute_activity(
            prepare, inp, start_to_close_timeout=timedelta(minutes=10), retry_policy=RETRY
        )
        if out["status"] == "failed":  # fail the workflow, not just its result, so the id may be started again
            self._stage = "failed"
            raise ApplicationError(f"close failed: {'; '.join(out['report']['errors'])}", non_retryable=True)
        if out["status"] != "awaiting_approval":
            self._stage = out["status"]  # blocked | failed | closed: nothing to approve
            return out
        escalations = 0
        ready = workflow.now()  # workflow time, so the wait is right under replay and time skipping
        self._stage = "awaiting_approval"
        while True:
            try:
                await workflow.wait_condition(
                    lambda: bool(self._approvals), timeout=timedelta(seconds=inp.approval_timeout_seconds)
                )
            except TimeoutError:
                final = escalations >= inp.max_escalations
                await workflow.execute_activity(
                    escalate,
                    args=[inp, escalations + 1, final],
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=RETRY,
                )
                if final:
                    self._stage = "expired"
                    return {"status": "expired", "escalations": escalations + 1}
                escalations += 1
                self._stage = f"escalated_{escalations}"
                continue
            sig = self._approvals.pop(0)
            try:
                out = await workflow.execute_activity(
                    decide,
                    args=[inp, sig, (workflow.now() - ready).total_seconds()],
                    start_to_close_timeout=timedelta(minutes=10),
                    retry_policy=RETRY,
                )
            except ActivityError as exc:  # the approver is refused: the approval is still pending for someone else
                workflow.logger.warning("close.approval_refused approver=%s cause=%s", sig.approver_id, exc.cause)
                self._stage = "approval_refused"
                continue
            if out["status"] == "unknown":  # no checkpoint to read: never report that as a finished close
                raise ApplicationError(f"no recorded state for {inp.entity} {inp.period}", non_retryable=True)
            self._stage = out["status"]
            return out


def tracing_interceptor() -> Any:
    """Temporal's own OpenTelemetry interceptor, so one trace covers start, workflow, activities and the graph spans
    inside them. Put it on `Client.connect(interceptors=[...])` (a worker built from that client uses it too).
    Call this in the worker process before the worker starts; it also switches tracing on there.

        client = await Client.connect(address, interceptors=[tracing_interceptor()])
        await Worker(client, task_queue=TASK_QUEUE, workflows=WORKFLOWS, activities=ACTIVITIES).run()

    In production: this runs in the worker service on Fargate, exporting to the collector sidecar.
    In this demo: no worker file exists (the tests build the worker), because the close has no deployed worker yet.
    """
    from temporalio.contrib.opentelemetry import TracingInterceptor

    from ..observability.langsmith_tracing import setup_langsmith
    from ..observability.otel import get_tracer, setup_tracing

    setup_tracing(private=True)
    setup_langsmith(private=True)
    return TracingInterceptor(get_tracer("temporalio"))


ACTIVITIES: list[Callable[..., Any]] = [prepare, decide, escalate]
WORKFLOWS = [MonthEndCloseWorkflow]
