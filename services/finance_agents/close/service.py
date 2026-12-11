"""The close's public entry points: `start_close`, `decide` and `status`, with what they need: the run's root spans
and metrics, the checkpoint read that keeps a thread inside its organization, resuming a run that died mid-way, and
the refusals (`DecisionRefused`, `decision_problem`) that leave a package waiting.

It deliberately holds no node and no topology (close/graph.py), no dependency wiring (close/wiring.py) and no report
layout (close/reporting.py). The API, the A2A server, the Temporal workflow, the events worker and the command line
all come through here; which checkpointer each of them ends up with is the table in close/wiring.py.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, NoReturn

from langgraph.types import Command
from opentelemetry.propagate import extract, inject
from opentelemetry.trace import Link, Span, get_current_span

from ..authz import audit
from ..contracts import Principal
from ..harness.runner import authorizer
from ..observability import metrics, usage
from ..observability.langsmith_tracing import langsmith_config
from ..observability.otel import get_tracer
from . import CLOSE_AGENT_VERSION, versions
from .graph import CloseState, _graph

# shortcut: spelled under `tool:` though it is not a tool, because authz/entities.py admits only retrieve, answer and
# tool:* actions; rename it `close:decide` when that file admits it.
DECIDE_ACTION = "tool:close_decide"


class DecisionRefused(Exception):
    """A decision refused before the graph resumes: the approval interrupt is not consumed and the package still waits.
    `code`: not_permitted_to_decide | preparer_cannot_decide | invalid_decision."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _checkpoint_id(thread_id: str) -> str:
    """The key the checkpointer stores this close under. The API's filing chat shares the Postgres saver and prefixes
    `filing:`, so a caller's thread id in one graph never extends the other's checkpoint chain. Not `checkpoint_ns`:
    LangGraph reserves it for subgraph paths ("" is the root graph, `|` separates a subgraph level), so prefixing leaves
    the root namespace untouched. Everything outside the checkpointer keeps the caller's plain id.

        graph             public thread id   saver key
        filing assistant  X                  filing:X
        month-end close   X                  close:X
    """
    return f"close:{thread_id}"


def _config(thread_id: str, trace_id: str | None = None) -> dict[str, Any]:
    """LangGraph's run config: the thread's checkpoint key, plus the tags and metadata (the plain thread id) that find
    the run in LangSmith when it is on."""
    return {"configurable": {"thread_id": _checkpoint_id(thread_id)}, **langsmith_config("close", thread_id, trace_id)}


async def _outcome(thread_id: str) -> dict[str, Any]:
    return _outcome_of(await _graph().aget_state(_config(thread_id)), thread_id)


def _outcome_of(snap: Any, thread_id: str) -> dict[str, Any]:
    tid = ((snap.values or {}).get("trace") or {}).get("trace_id")
    where = {"trace_id": tid} if tid else {}  # absent when tracing is off, so the output is unchanged
    package = next((i.value for t in snap.tasks for i in t.interrupts), None)
    if package is not None:
        return {"status": "awaiting_approval", "thread_id": thread_id, "package": package, **where}
    if report_ := (snap.values or {}).get("report", {}).get("status"):
        return {"status": report_, "thread_id": thread_id, "report": {**snap.values["report"], **where}, **where}
    return {"status": "unknown", "thread_id": thread_id}


async def _snapshot(principal: Principal, thread_id: str) -> Any:
    """The thread's checkpoint, for a member of the organization that started it only."""
    snap = await _graph().aget_state(_config(thread_id))
    started_by = (snap.values or {}).get("principal")
    if started_by and started_by["org_id"] != str(principal.org_id):
        raise PermissionError(f"thread {thread_id} belongs to another organization")
    return snap


def _midrun(snap: Any) -> bool:
    """Nodes are still due and none waits for a person: a worker died mid-run. The checkpoint holds what finished."""
    return bool(snap.next) and not any(t.interrupts for t in snap.tasks)


@contextmanager
def _span(
    name: str, who: Principal, entity: str, period: str, thread_id: str, release: dict[str, Any], **kwargs: Any
) -> Iterator[Span]:
    """One root span per close operation. Attributes name the run, never an amount, a memo or a token."""
    attributes = {
        "close.organization": who.org_slug,
        "close.entity": entity,
        "close.period": period,
        "close.thread_id": thread_id,
        "close.agent_version": CLOSE_AGENT_VERSION,
        "close.release_version": release["version"],
        "close.release_cohort": release["cohort"],
        "user.id": who.user_id,
    }
    usage.begin("close", who, thread_id, release)
    with get_tracer("finance_agents.close").start_as_current_span(name, attributes=attributes, **kwargs) as span:
        yield span


async def _observe(span: Span, thread_id: str) -> None:
    """What the run ended as, on its span; and, once the report exists, in the metrics (the one place they count)."""
    values = (await _graph().aget_state(_config(thread_id))).values
    withheld = sum(1 for c in values.get("commentary", []) if not c["grounded"])
    span.set_attribute("close.entries", len(values.get("entries", [])))
    span.set_attribute("close.explanations_withheld", withheld)
    for treatment in sorted({f["treatment"] for f in values.get("findings", [])}):
        span.set_attribute(f"close.findings.{treatment}", sum(f["treatment"] == treatment for f in values["findings"]))
    if report_ := values.get("report"):
        span.set_attribute("close.status", report_["status"])
        metrics.record_finished(report_, withheld)
    else:
        span.set_attribute("close.status", "awaiting_approval")


async def start_close(
    principal: Principal, entity: str, period: str, thread_id: str, *, books_ref: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Idempotent per thread: a retried start (the Temporal `prepare` activity) gets the run it already made, and one
    that died mid-run continues from its checkpoint. A run that ended `failed` is replaced instead. The agent version
    is assigned here, once, and kept in the run's
    state: a retry or a decision days later reuses it and never asks the rollout table again (close/versions.py).
    `books_ref` names the books snapshot for the run log (close/runlog.py).

        checkpoint state found                   action                              the caller gets back
        none for this thread                     new run; version pinned now         the new run's outcome
        run waiting for a person, or finished    nothing runs                        the stored outcome (old result)
          (report not `failed`)
        nodes still due, none waiting (a worker  graph resumes from the checkpoint   the outcome after the resume;
          died mid-run)                          with its pinned version and trace   same version, same trace
        report status `failed`                   thread deleted, then a new run       the new run's outcome; the
                                                 with a version pinned now           failed run is gone

    Tests: tests/test_close_lifecycle.py `test_starting_a_thread_twice_returns_the_same_run` (second row) and
    `test_a_refused_start_does_not_hold_the_period_for_the_next_caller` (fourth row);
    tests/test_close_lifecycle.py `test_start_close_after_a_crash_resumes_to_the_same_package` (third row).
    A caller from another organization gets `PermissionError` in every case."""
    snap = await _snapshot(principal, thread_id)
    if snap.values and not _midrun(snap):
        if (snap.values.get("report") or {}).get("status") != "failed":
            return await _outcome(thread_id)
        # A run that failed drafted and posted nothing (a refused caller, a read that errored): it must not hold the
        # period for whoever starts next. Its thread is deleted so the reducers start from empty, not on top of it.
        await _graph().checkpointer.adelete_thread(_checkpoint_id(thread_id))
        snap = await _snapshot(principal, thread_id)
    first = (snap.values or {}).get("trace") or {}
    release = (snap.values or {}).get("release") or versions.release_for(str(principal.org_id), entity).state()
    # A retry joins the first attempt's trace, so one close prepare stays one trace.
    with (
        _span(
            "close.prepare", principal, entity, period, thread_id, release, context=extract(first) if first else None
        ) as span,
        versions.applied(release["version"]),
    ):
        if snap.values:
            span.set_attribute("close.resumed", True)
            await _graph().ainvoke(None, _config(thread_id, first.get("trace_id")))
        else:
            carrier: dict[str, str] = {}
            inject(carrier)  # empty when tracing is off
            state: CloseState = {
                "principal": principal.model_dump(mode="json"),
                "entity": entity,
                "period": period,
                "thread_id": thread_id,
                "release": release,
                "books_ref": books_ref,
                "trace": {"trace_id": carrier["traceparent"].split("-")[1], "traceparent": carrier["traceparent"]}
                if carrier
                else {},
            }
            await _graph().ainvoke(state, _config(thread_id, state["trace"].get("trace_id")))
        out = await _outcome(thread_id)
        await _observe(span, thread_id)
    return out


def decision_problem(approved: list[str], rejected: dict[str, str], package: set[str] | None = None) -> str:
    """Why a decision is malformed, or "" when it is not. Always: no entry approved twice, none approved and rejected
    at once. With `package` (the package's entry ids) the decision must be whole:
    set(approved) | set(rejected) == package, so no id outside it and none left out. One decision answers the one
    approval interrupt, so a partial one would post some entries and strand the rest as drafts on a finished thread.
    An empty package (a clean month, or a year-end second run whose entries all posted earlier) is therefore confirmed
    with approved=[] and rejected={}. The API body model asks without `package`, for the shape only."""
    if len(set(approved)) != len(approved):
        return "an entry is approved more than once"
    if both := sorted(set(approved) & set(rejected)):
        return f"entries are approved and rejected at once: {', '.join(both)}"
    if package is None:
        return ""
    if unknown := sorted((set(approved) | set(rejected)) - package):
        return f"entries are not in the package: {', '.join(unknown)}"
    if undecided := sorted(package - set(approved) - set(rejected)):
        return f"every entry must be approved or rejected; not decided: {', '.join(undecided)}"
    return ""


async def _refuse(approver: Principal, thread_id: str, code: str, message: str) -> NoReturn:
    await audit.record("hitl", approver, {"close": thread_id, "refused": code}, thread_id)
    raise DecisionRefused(code, message)


async def decide(
    approver: Principal,
    thread_id: str,
    approved: list[str],
    rejected: dict[str, str] | None = None,
    *,
    waited_seconds: float | None = None,
) -> dict[str, Any]:
    """`waited_seconds`: the wait the caller measured (the Temporal workflow, whose clock is not this machine's).
    Raises DecisionRefused, before anything resumes, for a caller Cedar does not allow `tool:close_decide`, for the
    package's preparer, and for a malformed or partial decision (`decision_problem`: every entry in the package is
    approved or rejected, exactly once)."""
    snap = await _snapshot(approver, thread_id)
    midrun = _midrun(snap)
    if not midrun and not any(t.interrupts for t in snap.tasks):
        raise LookupError(f"nothing is pending for {thread_id}")
    values = snap.values
    who = approver.user_id
    allowed = await authorizer().decide(approver, DECIDE_ACTION, f"Org::{approver.org_id}", {"thread_id": thread_id})
    if not allowed.allow:
        await _refuse(approver, thread_id, "not_permitted_to_decide", f"{who} may not decide a close package")
    if who == values["principal"]["user_id"]:
        await _refuse(approver, thread_id, "preparer_cannot_decide", f"{who} prepared this package")
    package = {e["id"] for e in values.get("entries", [])}
    if not midrun and (problem := decision_problem(approved, rejected or {}, package)):
        await _refuse(approver, thread_id, "invalid_decision", problem)
    # A span LINK, not a parent: the decision is its own operation, possibly days after the prepare it answers.
    link = [Link(get_current_span(extract(values["trace"])).get_span_context())] if values.get("trace") else None
    release = values.get("release") or {"version": versions.CONTROL, "cohort": "control"}  # an older checkpoint
    with _span("close.decide", approver, values["entity"], values["period"], thread_id, release, links=link) as span:
        if midrun:
            # A node died after the approval (the ledger was reached, then the worker or a connection failed): the graph
            # is mid-run, not finished. Continue from the checkpoint; posted entries come back unchanged (idempotent).
            await _graph().ainvoke(None, _config(thread_id))
        else:
            waited = time.time() - values["prepared_at"] if waited_seconds is None else waited_seconds
            metrics.APPROVAL_WAIT.observe(max(waited, 0))
            resume: Any = Command(
                resume={"approved": approved, "rejected": rejected or {}},
                update={"approver": approver.model_dump(mode="json")},
            )
            await _graph().ainvoke(resume, _config(thread_id, (values.get("trace") or {}).get("trace_id")))
        out = await _outcome(thread_id)
        await _observe(span, thread_id)
    return out


async def closes(principal: Principal) -> list[dict[str, Any]]:
    """Every close the caller's organization started, newest first: thread id, entity, period, status (as `status`
    reports it), who prepared and who decided, when its latest checkpoint was written, and the entries it left in the
    ledger (`drafted`: ids the ledger should hold; `posted`: ids it should hold as posted). close/period_state.py
    turns these into each month's state.

    In production: a read model (a table of closes by organization, entity and period) written as each close moves.
    In this demo: a scan of the checkpointer for each close's first checkpoint (metadata step 0, one per thread), kept
        for the caller's organization only, because the demo has a few dozen closes and the checkpointer already
        records them."""
    found = []
    # Read the whole scan before any aget_state: AsyncPostgresSaver holds its connection lock while `alist` iterates,
    # so a read inside the loop waits for the loop forever.
    firsts = [t async for t in _graph().checkpointer.alist(None, filter={"use_case": "close", "step": 0})]
    for t in firsts:
        values, key = t.checkpoint["channel_values"], t.config["configurable"]["thread_id"]
        # a key without the prefix predates `_checkpoint_id`; `status` cannot reach it either
        if (values.get("principal") or {}).get("org_id") != str(principal.org_id) or not key.startswith("close:"):
            continue
        thread_id = key.removeprefix("close:")
        snap = await _graph().aget_state(_config(thread_id))
        latest, out = snap.values, _outcome_of(snap, thread_id)
        found.append(
            {
                "thread_id": thread_id,
                "entity": latest["entity"],
                "period": latest["period"],
                "status": out["status"],
                "prepared_by": latest["principal"]["user_id"],
                "decided_by": (latest.get("approver") or {}).get("user_id"),
                "at": snap.created_at,
                "drafted": sorted(e["id"] for e in latest.get("entries", [])),
                "posted": sorted(
                    {p["id"] for p in latest.get("posted", []) if p["ok"]}
                    | {e["id"] for e in latest.get("posted_earlier", [])}
                ),
            }
        )
    return sorted(found, key=lambda c: c["at"], reverse=True)


async def status(principal: Principal, thread_id: str) -> dict[str, Any]:
    await _snapshot(principal, thread_id)
    return await _outcome(thread_id)
