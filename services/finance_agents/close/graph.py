"""The month-end close as one LangGraph StateGraph. This module is the SUPERVISOR: it only routes between the
agents in team.py; every node is a thin call into the agent that owns the work.

  START -> bank, subledger, flux      three specialists in ONE superstep (parallel), results merged by reducers
        -> prepare -> review -> year_end -> blocked | failed -> report
                                         -> approve (interrupt) -> post -> report -> END

The team:
  bank, subledger  Reconciler  deterministic  reconcile the bank, tie out payables, one finding per exception
  flux             Analyst     model          prepaid reclasses and a cited reason for each flagged variance
  prepare          Preparer    deterministic  one draft entry per finding that needs one (as the preparer)
  review           Reviewer    deterministic  check the books after the drafts (trial balance, ledger cash)
  year_end         YearEnd     deterministic  at a fiscal year-end, the closing entry once the adjusting ones are posted
  approve          Controller  human          interrupt(): approve or reject each entry
  post, report     Supervisor                 posts approved entries AS THE APPROVER, closes the period if all posted

Two rules hold everywhere:
  1. The model never produces a number. Every figure comes from checks.py; the Analyst's text is withheld if it holds a
     figure the evidence lacks (code) or if the verifier does not find it grounded.
  2. The preparer cannot approve. The ledger refuses an approver who prepared the entry (separation of duties),
     and `post` runs under the approver's own principal, never the preparer's.
A tool error stops the run (`failed`); a blocker finding (a reconciliation that does not prove) stops it
(`blocked`); in both, nothing is posted.

In production: AsyncPostgresSaver as the checkpointer, so any worker can resume an approval days later.
In this demo: a per-process MemorySaver unless `configure(checkpointer=...)` passes one, because the close
    must run with the database down.
"""

from __future__ import annotations

import operator
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from opentelemetry.propagate import extract, inject
from opentelemetry.trace import Link, Span, get_current_span

from ..contracts import Principal, ToolCall
from ..gateway import get_gateway
from ..harness.registry import ToolRegistry
from ..harness.runner import run_tool
from ..interfaces import ModelGateway
from ..observability import metrics, usage
from ..observability.langsmith_tracing import langsmith_config
from ..observability.otel import get_tracer
from . import CLOSE_AGENT_VERSION, anomaly, checks, feedback, runlog, versions
from .memory import MemoryStore
from .memory import configure as configure_memory
from .team import Analyst, Controller, Preparer, Reconciler, Reviewer
from .tools import BooksSource, close_registry, demo_source
from .year_end import YearEnd


class CloseState(TypedDict, total=False):
    principal: dict[str, Any]  # the preparer, Principal.model_dump(mode="json")
    approver: dict[str, Any]  # set on resume
    entity: str
    period: str
    thread_id: str
    findings: Annotated[list[dict[str, Any]], operator.add]
    errors: Annotated[list[str], operator.add]
    commentary: list[dict[str, Any]]
    entries: list[dict[str, Any]]
    review: dict[str, Any]
    decision: dict[str, Any]
    posted: list[dict[str, Any]]
    report: dict[str, Any]
    trace: dict[str, str]  # the prepare span: trace_id and W3C traceparent, so a decision days later links back
    prepared_at: float  # when the package was ready, for the approval-wait metric
    release: dict[
        str, Any
    ]  # the version and cohort assigned once at start (close/versions.py); decide reads it, never the table
    books_ref: dict[str, Any] | None  # a reference to the books snapshot, for the run log (close/runlog.py)


# ---------- wiring (tests inject; defaults are built lazily) ----------
_gateway: ModelGateway | None = None
_registry: ToolRegistry | None = None
_books: BooksSource | None = None
_checkpointer: BaseCheckpointSaver | None = None
_compiled: Any = None


def configure(
    *,
    gateway: ModelGateway | None = None,
    registry: ToolRegistry | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
    books: BooksSource | None = None,
    memory: MemoryStore | None = None,
) -> None:
    """`books` must be the source `registry` was built with: the Reviewer and the report read the books directly.
    `memory` sets the close memory store; a bare `configure()` resets it too, so one call restores every default."""
    global _gateway, _registry, _checkpointer, _books, _compiled
    _gateway, _registry, _checkpointer, _books, _compiled = gateway, registry, checkpointer, books, None
    if memory or not (gateway or registry or checkpointer or books):
        configure_memory(memory)


def _gw() -> ModelGateway:
    global _gateway
    _gateway = _gateway or get_gateway()
    return _gateway


def _reg() -> ToolRegistry:
    global _registry
    _registry = _registry or close_registry()
    return _registry


def _src() -> BooksSource:
    return _books or demo_source


def _graph() -> Any:
    global _checkpointer, _compiled
    if _compiled is None:
        g = StateGraph(CloseState)
        for name, fn in (
            ("bank", bank),
            ("subledger", subledger),
            ("flux", flux),
            ("prepare", prepare),
            ("review", review),
            ("year_end", year_end),
            ("approve", approve),
            ("post", post),
            ("report", report),
        ):
            g.add_node(name, fn)
        for specialist in ("bank", "subledger", "flux"):
            g.add_edge(START, specialist)
        g.add_edge(["bank", "subledger", "flux"], "prepare")
        g.add_edge("prepare", "review")
        g.add_edge("review", "year_end")
        g.add_conditional_edges("year_end", after_review, ["approve", "report"])
        g.add_edge("approve", "post")
        g.add_edge("post", "report")
        g.add_edge("report", END)
        _checkpointer = _checkpointer or MemorySaver()
        _compiled = g.compile(checkpointer=_checkpointer)
    return _compiled


def _config(thread_id: str, trace_id: str | None = None) -> dict[str, Any]:
    """LangGraph's run config: the thread, plus the tags and metadata that find the run in LangSmith when it is on."""
    return {"configurable": {"thread_id": thread_id}, **langsmith_config("close", thread_id, trace_id)}


def _stopped(state: CloseState) -> str | None:
    """Why the run may not go on to approval: 'failed' (a tool error) or 'blocked' (a blocker finding)."""
    if state.get("errors"):
        return "failed"
    if any(f["level"] == "blocker" for f in state.get("findings", [])):
        return "blocked"
    return None


# ---------- nodes ----------
async def bank(state: CloseState) -> dict[str, Any]:
    return await Reconciler(_reg()).bank(state)  # type: ignore[arg-type]


async def subledger(state: CloseState) -> dict[str, Any]:
    return await Reconciler(_reg()).subledger(state)  # type: ignore[arg-type]


async def flux(state: CloseState) -> dict[str, Any]:
    return await Analyst(_reg(), _gw()).review(state)  # type: ignore[arg-type]


async def prepare(state: CloseState) -> dict[str, Any]:
    if _stopped(state):  # nothing is drafted while a reconciliation does not prove or a read failed
        return {}
    return await Preparer(_reg()).draft(state)  # type: ignore[arg-type]


async def review(state: CloseState) -> dict[str, Any]:
    if state.get("errors"):
        return {}
    return {**Reviewer(_src()).check(state), "prepared_at": time.time()}  # type: ignore[arg-type]


async def year_end(state: CloseState) -> dict[str, Any]:
    return await YearEnd(_reg(), _src()).propose(state)  # type: ignore[arg-type]


def after_review(state: CloseState) -> str:
    return "report" if _stopped(state) else "approve"


def _package(state: CloseState) -> dict[str, Any]:
    findings = sorted(state["findings"], key=lambda f: f["id"])
    by_id = {f["id"]: f for f in findings}
    books = _src()(Principal(**state["principal"]), state["entity"], state["period"])
    running, entries = dict(books.trial_balance), []
    for e in state.get("entries", []):  # balances are computed here, once; a client only formats them
        after = checks.apply_entries(running, [checks.JournalEntry(**e)])
        touched = sorted({line["account"] for line in e["lines"]})
        f = by_id[e["source"]]  # the finding's evidence holds the guarded copy of any outsider's text
        entries.append(
            {
                **e,
                "why": f["summary"],
                "finding": {k: f[k] for k in ("id", "kind", "evidence")},
                "balances": [
                    {"account": a, "name": books.chart[a], "before_cents": running[a], "after_cents": after[a]}
                    for a in touched
                ],
            }
        )
        running = after
    touched_all = sorted({b["account"] for e in entries for b in e["balances"]})
    named = {*touched_all, *(i["account"] for i in state.get("review", {}).get("worth_a_look", {}).get("items", []))}
    attention = {f["id"]: f["attention"] for f in findings if "attention" in f}
    return {
        "agent_version": CLOSE_AGENT_VERSION,
        "entity": state["entity"],
        "period": state["period"],
        "prepared_by": state["principal"]["user_id"],
        "entries": entries,
        "accounts": {a: books.chart[a] for a in sorted(named) if a in books.chart},
        "trial_balance": {
            "before": {a: books.trial_balance[a] for a in touched_all},
            "after": {a: running[a] for a in touched_all},
        },
        "timing": [f for f in findings if f["treatment"] == "timing"],
        "needs_a_person": anomaly.by_attention([f for f in findings if f["treatment"] == "human"]),
        "commentary": anomaly.by_attention(
            [
                {
                    **c,
                    **({"attention": a} if (a := attention.get(f"variance:{c['account']}:{state['period']}")) else {}),
                }
                for c in state.get("commentary", [])
            ]
        ),
        "review": state.get("review", {}),
        "release": state.get("release"),
    }


async def approve(state: CloseState) -> dict[str, Any]:
    """Only the interrupt: a node re-runs from its top on resume, so nothing with a side effect may precede it."""
    return {"decision": Controller().ask(_package(state))}


async def post(state: CloseState) -> dict[str, Any]:
    approver = Principal(**state["approver"])
    registry, thread = _reg(), state["thread_id"]
    reviewed = {e["id"]: e for e in state.get("entries", [])}
    decision = state.get("decision", {})
    posted: list[dict[str, Any]] = []
    for entry_id in decision.get("approved", []):
        if entry_id not in reviewed:
            posted.append({"id": entry_id, "ok": False, "error": "not_in_package"})
            continue
        call = ToolCall(tool="post_journal_entry", arguments={"entry_id": entry_id}, idempotency_key=entry_id)
        res = await run_tool(approver, call, thread, registry, approved=True)
        posted.append({"id": entry_id, "ok": res.ok, "error": res.error})
    # shortcut: a rejected entry stays a draft and `close_period` refuses while a draft exists, so the period stays open
    # until a person resolves the entry in the ledger; there is no void door, upgrade when the ledger gets one.
    for entry_id, note in decision.get("rejected", {}).items():
        if entry_id in reviewed:
            await feedback.record_rejection(approver, reviewed[entry_id], note, thread)
    await feedback.record_decision(approver, state, posted)  # labels for the next close; never read back into this one
    done = {p["id"] for p in posted if p["ok"]}
    if any(f["kind"] == "entry_refused" for f in state.get("findings", [])):
        reason = "an entry could not be drafted and must be booked by a person"
    elif done != set(reviewed):
        reason = "some entries were rejected or refused and remain drafts"
    else:
        res = await run_tool(
            approver,
            ToolCall(
                tool="close_period",
                arguments={"entity": state["entity"], "period": state["period"]},
                idempotency_key=f"close:{state['entity']}:{state['period']}",
            ),
            thread,
            registry,
            approved=True,
        )
        reason = "" if res.ok else f"close_period: {res.error}"
    return {"posted": posted, "report": {"reason": reason}}


async def report(state: CloseState) -> dict[str, Any]:
    stopped = _stopped(state)
    reason = (state.get("report") or {}).get("reason", "")
    status = stopped or ("open" if reason else "closed")
    if stopped == "failed":
        reason = "; ".join(state["errors"])
    elif stopped:
        reason = "a reconciliation does not prove"
    ok_ids = {p["id"] for p in state.get("posted", []) if p["ok"]}
    entries = [{**e, "status": "posted" if e["id"] in ok_ids else "draft"} for e in state.get("entries", [])]
    snapshot = None
    try:
        books = snapshot = _src()(Principal(**state["principal"]), state["entity"], state["period"])
        adjusted = checks.apply_entries(
            books.trial_balance, [checks.JournalEntry(**e) for e in entries if e["status"] == "posted"]
        )
        before, accounts = books.trial_balance, books.chart
    except KeyError:
        adjusted, before, accounts = {}, {}, {}
    final = {
        "agent_version": CLOSE_AGENT_VERSION,
        "release": state.get("release"),
        "status": status,
        "reason": reason,
        "entity": state["entity"],
        "period": state["period"],
        "findings": sorted(state.get("findings", []), key=lambda f: f["id"]),
        # The controller approved the package knowing these; a closed period still names what it carries.
        "carried_forward": [f["summary"] for f in state.get("findings", []) if f["treatment"] == "human"],
        "commentary": state.get("commentary", []),
        "entries": entries,
        "posted": state.get("posted", []),
        "accounts": accounts,
        "unadjusted_trial_balance": before,
        "adjusted_trial_balance": adjusted,
        "trial_balance_sums_to_zero": bool(adjusted) and sum(adjusted.values()) == 0,
        "errors": state.get("errors", []),
    }
    # never raises: a log failure does not change the close
    runlog.append(state, final, time.time(), snapshot)  # type: ignore[arg-type]
    return {"report": final}


# ---------- entry points ----------
async def _outcome(thread_id: str) -> dict[str, Any]:
    snap = await _graph().aget_state(_config(thread_id))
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
    `books_ref` names the books snapshot for the run log (close/runlog.py)."""
    snap = await _snapshot(principal, thread_id)
    if snap.values and not _midrun(snap):
        if (snap.values.get("report") or {}).get("status") != "failed":
            return await _outcome(thread_id)
        # A run that failed drafted and posted nothing (a refused caller, a read that errored): it must not hold the
        # period for whoever starts next. Its thread is deleted so the reducers start from empty, not on top of it.
        await _graph().checkpointer.adelete_thread(thread_id)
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


async def decide(
    approver: Principal,
    thread_id: str,
    approved: list[str],
    rejected: dict[str, str] | None = None,
    *,
    waited_seconds: float | None = None,
) -> dict[str, Any]:
    """`waited_seconds`: the wait the caller measured (the Temporal workflow, whose clock is not this machine's)."""
    snap = await _snapshot(approver, thread_id)
    midrun = _midrun(snap)
    if not midrun and not any(t.interrupts for t in snap.tasks):
        raise LookupError(f"nothing is pending for {thread_id}")
    values = snap.values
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


async def status(principal: Principal, thread_id: str) -> dict[str, Any]:
    await _snapshot(principal, thread_id)
    return await _outcome(thread_id)
