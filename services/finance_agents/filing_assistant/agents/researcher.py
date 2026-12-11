"""Researcher (deterministic): runs the planned tool calls and collects the evidence (graph node `act`).

It owns the order and fit of the calls, the facts-first rule for a figure, the calculator step for a change between two
periods and the approval order. Which facts answer (fact_selection.py) and the action door and wording (actions.py)
live beside it. It deliberately never imports the model gateway (tests/test_architecture.py pins this)
and never decides a permission: every call goes through `harness.runner.run_tool`.

One turn of `research`, in the order the code runs it:

  step                              what happens                                       function
  1 add the search, fit to budget   a missing search is appended; trailing calls past   `research`, `_fit`
                                    the remaining tool-call budget are dropped
  2 facts first (numeric intents)   facts_sql sorted before search_documents            `research`
  3 approval ordering               every write/money call on the caller's menu asks    `research`, Approver.ask
                                    the Approver BEFORE any call runs (a resume never
                                    repeats a read); a denial becomes an outcome
  4 retrieval and tool calls        each call goes through the door; the search is      `research`, `_tool`
                                    skipped when facts came back
  5 evidence assembly               repeats and years chosen; two periods of one        `select_facts`, `_change`
                                    concept add a calculator-derived change row (the
                                    difference, plus the percentage unless the earlier
                                    value is zero), charged to the same budget
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from typing import TYPE_CHECKING, Any, ClassVar

from ...contracts import AnswerReason, RiskLevel, ToolCall, ToolResult
from ...harness import runner
from ...harness.budget import TurnBudget
from ...harness.registry import ToolRegistry
from . import actions
from .actions import HITL_RISKS
from .approver import Approver
from .fact_selection import change_expressions, change_line, comparison_pair, select_facts
from .plumbing import Kind, ev, principal_of, status

if TYPE_CHECKING:
    from ..graph import TurnState

NUMERIC_INTENTS = {"numeric", "compare"}


class Researcher:
    """Deterministic, no model: runs the planned calls in order through `harness.runner.run_tool` (Cedar,
    idempotency, breaker, audit), fits them to the budget, asks the Approver before a write/money call and
    collects the evidence (facts, chunks) plus the write outcomes. For a figure the structured facts ARE the
    evidence: the document search is skipped when facts came back and runs as the fallback when none did."""

    name: ClassVar[str] = "Researcher"
    kind: ClassVar[Kind] = "deterministic"

    def __init__(self, registry: ToolRegistry, approver: Approver) -> None:
        self.registry, self.approver = registry, approver

    _select = staticmethod(select_facts)  # kept as a name tests/test_filing_routing.py reaches

    def _risk(self, tool: str) -> RiskLevel:
        return actions.risk_of(self.registry, tool)

    def door_calls(self, question: str, offered: list[str]) -> list[ToolCall]:
        return actions.door_calls(self.registry, question, offered)

    async def _change(
        self, state: TurnState, facts: list[dict[str, Any]], budget: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
        """A comparison question with exactly two periods of one concept: the difference and the percent change,
        computed by the `calculator` tool through the door (on the timeline, charged to the budget); from a zero
        earlier value only the difference. Returns (evidence rows, tool events, budget); no row when the caller's
        role may not use the calculator, the budget has no room for the calls, or a call fails."""
        left = TurnBudget(**budget)
        pair = comparison_pair(facts)
        expressions = change_expressions(*pair) if pair else []
        if (
            state["understood"]["intent"] != "compare"
            or pair is None
            or "calculator" not in {t.name for t in self.registry.specs_for(principal_of(state))}
            or left.tool_calls - left.tool_calls_used < len(expressions)
        ):
            return [], [], budget
        old, new = pair
        events: list[dict[str, Any]] = []
        results: list[float] = []
        for expression in expressions:
            call = ToolCall(tool="calculator", arguments={"expression": expression})
            res, e, budget = await self._tool({**state, "budget": budget}, call, approved=False)
            events.append(e)
            if not res.ok:
                return [], events, budget
            results.append(float(res.output["value"]))
        return (
            [{**new, "line": change_line(old, new, results[0], results[1] if len(results) > 1 else None)}],
            events,
            budget,
        )  # cited to the later fact's document

    @staticmethod
    def _fit(calls: list[ToolCall], remaining: int) -> list[ToolCall]:
        """Drop trailing calls until the turn's tool-call budget holds them all; the search always stays."""
        drop = max(len(calls) - remaining, 0)
        kept: list[ToolCall] = []
        for c in reversed(calls):
            if drop and c.tool != "search_documents":
                drop -= 1
                continue
            kept.append(c)
        return kept[::-1]

    @staticmethod
    def _idem_key(thread_id: str, call: ToolCall) -> str:
        canon = json.dumps(call.arguments, sort_keys=True, separators=(",", ":"), default=str)
        return f"{thread_id}:{call.tool}:{hashlib.sha256(canon.encode()).hexdigest()[:16]}"

    async def _tool(
        self, state: TurnState, call: ToolCall, *, approved: bool
    ) -> tuple[ToolResult, dict[str, Any], dict[str, Any]]:
        """Run one tool through the harness door, charging the turn budget. Returns (result, event, budget)."""
        budget = TurnBudget(**state["budget"])
        budget.charge(tool_calls=1)
        res = await runner.run_tool(principal_of(state), call, state["thread_id"], self.registry, approved=approved)
        e = ev("tool", tool=res.tool, ok=res.ok, latency_ms=res.latency_ms, from_cache=res.from_cache, error=res.error)
        return res, e, asdict(budget)

    async def research(self, state: TurnState) -> tuple[dict[str, Any], list[tuple[str, AnswerReason]]]:
        """Returns (state update for the act node, write outcomes as (sentence, Answer.reason))."""
        calls = [ToolCall(**c) for c in state["planned_tools"]]
        u = state["understood"]
        numeric = u["intent"] in NUMERIC_INTENTS
        if not any(c.tool == "search_documents" for c in calls) and u["intent"] not in ("out_of_scope", "action"):
            # A question is never answered without a retrieval attempt, whatever the model planned.
            calls.append(
                ToolCall(
                    tool="search_documents",
                    arguments={"query": u["original"], "rewritten": u["rewritten"], "intent": u["intent"]},
                )
            )
        b0 = TurnBudget(**state["budget"])
        calls = self._fit(calls, b0.tool_calls - b0.tool_calls_used)
        if numeric:
            calls.sort(key=lambda c: c.tool == "search_documents")  # facts first; the search is the fallback
        # Approvals first, so a resume re-running this node never repeats a read; the human's wait is not turn time.
        # Only a tool that was on this caller's menu at plan time earns an approval card: anything else goes
        # straight to the door, where Cedar refuses it. (Plan time, so a resume asks the same question again.)
        offered = set(state.get("offered") or [])
        gated = {
            i: await self.approver.ask(state, c)
            for i, c in enumerate(calls)
            if self._risk(c.tool) in HITL_RISKS and c.tool in offered
        }
        budget = {**state["budget"], "deadline": TurnBudget().deadline} if gated else state["budget"]
        events: list[dict[str, Any]] = []
        chunks: list[dict[str, Any]] = []
        found: list[dict[str, Any]] = []
        outcomes: list[tuple[str, AnswerReason]] = []
        ran: list[str] = []
        skipped = False
        for i, call in enumerate(calls):
            if i in gated and not gated[i]:
                events.append(ev("tool", tool=call.tool, ok=False, latency_ms=0, from_cache=False, error="denied"))
                noun = call.tool.split("_")[-1]
                outcomes.append((f"The {noun} was not approved; nothing was changed.", "action_denied"))
                continue
            if call.tool == "search_documents":
                if numeric and found:
                    skipped = True
                    continue
                call.arguments.setdefault("thread_id", state["thread_id"])
            if i in gated:
                call.idempotency_key = call.idempotency_key or self._idem_key(state["thread_id"], call)
            res, e, budget = await self._tool({**state, "budget": budget}, call, approved=i in gated)
            events.append(e)
            ran.append(call.tool)
            if call.tool == "search_documents":
                got = res.output["chunks"] if res.ok else []
                chunks.extend(got)
                summary = [
                    {
                        "document_id": c["document_id"],
                        "title": c.get("title"),
                        "section": c.get("section"),
                        "score": c.get("score"),
                    }
                    for c in got
                ]
                events.append(
                    ev(
                        "retrieval",
                        candidate_count=res.output.get("candidate_count", 0) if res.ok else 0,
                        chunks=summary,
                    )
                )
            elif call.tool == "facts_sql" and res.ok:
                found.extend(res.output["facts"])
            elif self._risk(call.tool) in HITL_RISKS:
                outcomes.append(actions.outcome(self.registry, state, call, res))
        found = select_facts(found, u.get("period_hint"))
        change, calc_events, budget = await self._change(state, found, budget)
        ran += [e["data"]["tool"] for e in calc_events]
        message = f"ran={ran}" + ("; facts answered it, document search skipped" if skipped else "")
        update = {
            "node": "act",
            "chunks": chunks,
            "facts": found + change,
            "budget": budget,
            "events": [status(self, "act", message), *events, *calc_events],
        }
        return update, outcomes
