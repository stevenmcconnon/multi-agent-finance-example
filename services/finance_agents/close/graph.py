"""The month-end close as one LangGraph StateGraph. This module is the SUPERVISOR: it only routes between the
agents in close/agents/; every node is a thin call into the agent that owns the work.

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
  1. The model never originates or calculates an accounting amount or a journal line. It may repeat figures that code
     computed and handed to it as evidence. Code withholds an explanation with a figure, a sign or a rise or fall
     word that evidence lacks (presentation.number_gate), as does a verifier that does not find it grounded; a number
     spelled out in words, a true figure on the wrong account or period, or another direction word only the verifier
     checks, and it is a model, not a proof. The ranking model produces attention scores only, never an accounting
     amount, an entry or a status.
  2. The preparer cannot approve. `service.decide` refuses the preparer, and anyone Cedar does not allow
     `tool:close_decide` (admins only), before the approval is resumed, so a refused decision leaves the package
     waiting; the ledger refuses an approver who prepared the entry as well (separation of duties), and `post` runs
     under the approver's own principal, never the preparer's.
A tool error stops the run (`failed`); a blocker finding (a reconciliation that does not prove) stops it
(`blocked`); in both, nothing is posted.

An entry an earlier run of the same period already posted comes back from the ledger as posted (an entry's id is a
hash of its content). It is kept apart as `posted_earlier`: history the arithmetic starts from, shown to the controller
and never in the approval package's `entries`, so nothing is approved twice.

It owns the state, the topology and the nodes. It deliberately does not own the injected dependencies and the
checkpointer lifecycle (close/wiring.py), the public start/decide/status (close/service.py) or the layout of the
package and report (close/reporting.py).
"""

from __future__ import annotations

import operator
import time
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from ..contracts import Principal, ToolCall
from ..harness.runner import run_tool
from . import feedback, reporting, runlog, wiring
from .agents import Analyst, Controller, Preparer, Reconciler, Reviewer
from .wiring import _gw, _reg, _src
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
    entries: list[dict[str, Any]]  # drafts only: what the controller decides
    posted_earlier: list[dict[str, Any]]  # entries an earlier run of the period posted: history, never re-approved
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


def _graph() -> Any:
    if wiring._compiled is None:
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
        wiring._checkpointer = wiring._checkpointer or MemorySaver()
        wiring._compiled = g.compile(checkpointer=wiring._checkpointer)
    return wiring._compiled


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


async def approve(state: CloseState) -> dict[str, Any]:
    """Only the interrupt: a node re-runs from its top on resume, so nothing with a side effect may precede it."""
    return {"decision": Controller().ask(reporting.package(state, _src()))}


# What `post` leaves, per decision (the report node turns a reason into status "open", no reason into "closed"):
#   decision                         close_period  report reason                                             status
#   all approved, all posted         called, ok    none                                                      closed
#   one rejected                     not called    some entries were rejected or refused and remain drafts   open
#   a post refused (ledger error)    not called    some entries were rejected or refused and remain drafts   open
#   year-end closing still required  refused       close_period: year_end_closing_required                   open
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
    final, snapshot = reporting.final_report(state, _src(), _stopped(state))
    # never raises: a log failure does not change the close
    runlog.append(state, final, time.time(), snapshot)  # type: ignore[arg-type]
    return {"report": final}
