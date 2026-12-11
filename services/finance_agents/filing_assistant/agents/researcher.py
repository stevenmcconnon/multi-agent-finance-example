"""Researcher (deterministic): runs the planned tool calls and collects the evidence (graph node `act`).

It owns the order and fit of the calls, the facts-first rule for a figure, the calculator step for a change between two
periods and the write outcomes. It deliberately never imports the model gateway (tests/test_architecture.py pins this)
and never decides a permission: every call goes through `harness.runner.run_tool`.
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
from ..evidence import CONCEPT_LABELS, _money, _period
from .approver import Approver
from .plumbing import Kind, ev, principal_of, status

if TYPE_CHECKING:
    from ..graph import TurnState

HITL_RISKS = {RiskLevel.write, RiskLevel.money}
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

    def _risk(self, tool: str) -> RiskLevel:
        """Unknown to the registry -> treated as read; run_tool's Cedar check refuses it anyway."""
        try:
            return self.registry.get(tool).spec.risk
        except KeyError:
            return RiskLevel.read

    def door_calls(self, question: str, offered: list[str]) -> list[ToolCall]:
        """An action request for a write tool this caller was NOT offered still goes through the door, so the
        refusal is Cedar's decision with an audit row, not something implied by a hidden menu. The model never
        sees these tools. shortcut: the tool is matched by the noun in its name ("ticket" for create_ticket);
        with many write tools, have the understand step name the requested tool."""
        q = question.lower()
        return [
            ToolCall(tool=name, arguments={"title": question[:200]})
            for name in self.registry.names()
            if name not in offered and self._risk(name) in HITL_RISKS and name.split("_")[-1] in q
        ]

    @staticmethod
    def _select(facts: list[dict[str, Any]], period_hint: str | None) -> list[dict[str, Any]]:
        """Drop repeats of one (entity, concept, period, value), then keep the fiscal years the question named
        when any fact matches one; a question that names no year gets only the latest period of each (entity,
        concept). The fiscal year is the year the period ENDS: the `fy` in EDGAR's provenance is the fiscal year
        of the FILING (2026 on every row of a fiscal-2026 10-K), so it cannot tell a filing's three reported
        years apart."""
        unique = list({(f["entity"], f["concept"], f["period_end"], f["value"]): f for f in facts}.values())
        if not period_hint:
            latest: dict[tuple[str, str], dict[str, Any]] = {}
            for f in unique:  # two XBRL revenue concepts are one thing to the reader: keyed by the label
                key = (f["entity"], CONCEPT_LABELS.get(f["concept"], f["concept"]))
                if key not in latest or str(f["period_end"]) > str(latest[key]["period_end"]):
                    latest[key] = f
            return list(latest.values())
        years = set(period_hint.split(","))
        named = [f for f in unique if str(f.get("period_end") or "")[:4] in years]
        return named or unique

    async def _change(
        self, state: TurnState, facts: list[dict[str, Any]], budget: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
        """A comparison question with exactly two periods of one concept: the difference and the percent change,
        computed by the `calculator` tool through the door (on the timeline, charged to the budget). Returns
        (evidence rows, tool events, budget); no row when the caller's role may not use the calculator, the budget
        has no room for the two calls, or a call fails."""
        left = TurnBudget(**budget)
        if (
            state["understood"]["intent"] != "compare"
            or len(facts) != 2
            or len({(f["entity"], f["concept"], f["unit"]) for f in facts}) != 1
            or facts[0]["period_end"] == facts[1]["period_end"]
            or "calculator" not in {t.name for t in self.registry.specs_for(principal_of(state))}
            or left.tool_calls - left.tool_calls_used < 2
        ):
            return [], [], budget
        old, new = sorted(facts, key=lambda f: str(f["period_end"]))
        a, b = float(old["value"]), float(new["value"])
        events: list[dict[str, Any]] = []
        results: list[float] = []
        for expression in (f"{b!r} - {a!r}", f"({b!r} - {a!r}) / {abs(a)!r} * 100"):
            call = ToolCall(tool="calculator", arguments={"expression": expression})
            res, e, budget = await self._tool({**state, "budget": budget}, call, approved=False)
            events.append(e)
            if not res.ok:
                return [], events, budget
            results.append(float(res.output["value"]))
        label = CONCEPT_LABELS.get(new["concept"], new["concept"])
        line = (
            f"Change in {new['entity']} {label} from {_period(old)} to {new['period_end']}: "
            f"{_money(results[0], new['unit'], '+')} ({results[1]:+.1f}%), computed by the calculator tool."
        )
        return [{**new, "line": line}], events, budget  # cited to the later fact's document

    def _outcome(self, state: TurnState, call: ToolCall, res: ToolResult) -> tuple[str, AnswerReason]:
        """A write call's result as (sentence a person can read, Answer.reason)."""
        noun = call.tool.split("_")[-1]
        if res.ok:
            out = res.output if isinstance(res.output, dict) else {}
            if "ticket_id" in out:
                return f"Ticket {out['ticket_id']} created: {out.get('title', '')}.", "action_done"
            return f"{call.tool} completed.", "action_done"
        if res.error == "forbidden":
            roles = ", ".join(principal_of(state).roles) or "none"
            needs = " or ".join(self.registry.get(call.tool).spec.required_roles) or "a permitted"
            verb = call.tool.replace("_", " ")
            return (
                f"Your role ({roles}) may not {verb}s; that needs the {needs} role. Nothing was changed.",
                "action_forbidden",
            )
        return f"The {noun} request failed: {res.error}.", "action_failed"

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
                outcomes.append(self._outcome(state, call, res))
        found = self._select(found, u.get("period_hint"))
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
