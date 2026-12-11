"""L6: one turn as a LangGraph StateGraph. This module is the SUPERVISOR: deterministic routing between the
agents in agents/, checkpointed and replayable; every node is a thin call into the agent that owns the work.

  understand -> policy -> plan -> act (interrupt for write/money tools) -> generate -> verify -> answer | abstain

The team is tabled in agents/__init__.py (docs/CONTRACTS.md "The agent team"). Notes per node:
  plan      An action request for a write tool NOT on the caller's menu is planned here without the model, so the door
            refuses it (Cedar, audited).
  act       Every planned call goes through `harness.runner.run_tool`; a write/money call on the caller's menu first
            suspends the turn with interrupt(), resumed by approve(); a denied call is a `tool` event ok=False.
  generate  No evidence -> the model is never called.
  verify    Ungrounded -> one regeneration, then abstain.
  answer | abstain  Every Answer carries `reason` and a sentence a person can read for it (ABSTAIN_MESSAGES).

Everything the model sees came back from `run_tool`. Models are reached through gateway/, Postgres only
through the checkpointer; nothing here imports a vendor SDK.

It owns the state, the topology and the nodes. It deliberately does not own the injected dependencies and the
checkpointer lifecycle (filing_assistant/wiring.py), the public run/stream/approve/replay and thread ownership
(filing_assistant/service.py), the citation renumbering (filing_assistant/citations.py) or the evidence
(filing_assistant/evidence.py).

In production: Bedrock proposes the tool calls.
In this demo: with HR_MODEL_BACKEND=fake the plan is a deterministic heuristic (gateway/fake.py `plan_heuristic`),
because the offline stub is not a model.
"""

from __future__ import annotations

import time
from dataclasses import asdict
from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from ..authz import audit
from ..contracts import Answer, AnswerReason, ModelRole, Verification
from ..gateway import ABSTAIN_TEXT, take_notes
from ..harness.budget import TurnBudget
from ..interfaces import ModelRefused
from . import wiring
from .agents import Approver, Guard, Judge, Planner, Researcher, Writer
from .agents.plumbing import ev as _ev
from .agents.plumbing import principal_of, status
from .citations import number_citations
from .evidence import evidence as _evidence
from .wiring import _gw, _reg

MAX_GENERATE_ATTEMPTS = 2
# What the reader is told when the turn does not answer, per Answer.reason (docs/CONTRACTS.md).
ABSTAIN_MESSAGES = {
    "no_relevant_evidence": "None of the documents you are allowed to read answer that question.",
    "out_of_scope": (
        "That is not a question about the filings. Ask about a company's reports, or try one of the examples."
    ),
    "not_grounded": "A draft answer was written but failed verification against the evidence, so it was withheld.",
    "policy_denied": "Your account is not permitted to ask questions here.",
    "model_declined": "The model declined to answer this request.",
}


class TurnState(TypedDict, total=False):
    principal: dict[str, Any]  # Principal.model_dump(mode="json"); never from the prompt
    question: str
    thread_id: str
    started: float
    node: str  # last node that ran (replay)
    understood: dict[str, Any]
    policy: dict[str, Any]
    chunks: list[dict[str, Any]]
    facts: list[dict[str, Any]]
    draft: str
    verification: dict[str, Any]
    answer: dict[str, Any] | None
    planned_tools: list[dict[str, Any]]  # ToolCall.model_dump(); the model's picks, capped by the budget
    offered: list[str]  # the tool names on this principal's menu at plan time
    declined: bool  # the model refused (gateway raised ModelRefused)
    attempts: int
    budget: dict[str, Any]  # dataclasses.asdict(TurnBudget)
    events: list[dict[str, Any]]  # this node's TurnEvents; read from `updates` stream mode


def _graph() -> Any:
    if wiring._compiled is None:
        g = StateGraph(TurnState)
        for name, fn in (
            ("understand", understand),
            ("policy", policy),
            ("plan", plan),
            ("act", act),
            ("generate", generate),
            ("verify", verify),
            ("answer", answer),
            ("abstain", abstain),
        ):
            g.add_node(name, fn)
        g.add_edge(START, "understand")
        g.add_edge("understand", "policy")
        g.add_conditional_edges("policy", route, ["plan", "abstain"])
        g.add_conditional_edges("plan", after_plan, ["act", "abstain"])
        g.add_conditional_edges("act", after_act, ["generate", END])
        g.add_conditional_edges("generate", after_generate, ["verify", "abstain"])
        g.add_conditional_edges("verify", after_verify, ["answer", "generate", "abstain"])
        for terminal in ("answer", "abstain"):
            g.add_edge(terminal, END)
        wiring._compiled = g.compile(checkpointer=wiring._checkpointer or MemorySaver())
    return wiring._compiled


# ---------- helpers ----------
def _notes() -> str:
    """Anything the gateway did instead of the model call this node asked for (a deterministic fallback after
    a model error), appended to the node's status message so the screen never claims a step that did not happen."""
    return "".join(f"; {n}" for n in take_notes())


def _model_name() -> str:
    gw = _gw()
    return getattr(gw, "model_name", None) or str(getattr(gw, "models", {}).get(ModelRole.generate, type(gw).__name__))


async def _finish(state: TurnState, ans: Answer, node: str, **extra: Any) -> dict[str, Any]:
    payload = ans.model_dump(mode="json")
    await audit.record(
        "answer",
        principal_of(state),
        {
            "abstained": ans.abstained,
            "citations": payload["citations"],
            "model": _model_name(),
            "grounded": ans.verification.grounded if ans.verification else None,
            "latency_ms": int((time.time() - state["started"]) * 1000),
            "reason": ans.reason,
            **extra,
        },
        state["thread_id"],
    )
    return {"node": node, "answer": payload, "events": [_ev("answer", **payload)]}


# ---------- nodes: each one hands the work to its agent ----------
async def understand(state: TurnState) -> dict[str, Any]:
    planner = Planner(_gw(), _reg())
    q = await planner.understand(state["question"])
    message = f"intent={q.intent.value} entities={q.entities}" + _notes()
    return {
        "node": "understand",
        "understood": q.model_dump(mode="json"),
        "events": [status(planner, "understand", message)],
    }


async def policy(state: TurnState) -> dict[str, Any]:
    guard = Guard()
    dumped = await guard.decide(state)
    return {
        "node": "policy",
        "policy": dumped,
        "events": [_ev("policy", **dumped)],  # the one Guard row; a status event would say the same thing twice
    }


def route(state: TurnState) -> str:
    return "plan" if state["policy"]["allow"] else "abstain"


async def plan(state: TurnState) -> dict[str, Any]:
    planner = Planner(_gw(), _reg())
    calls, offered = await planner.plan(state)
    events = [status(planner, "plan", f"offered={offered} planned={[c.tool for c in calls]}" + _notes())]
    if state["understood"]["intent"] == "action" and (
        refused := Researcher(_reg(), Approver()).door_calls(state["question"], offered)
    ):
        # The door refuses, never the menu: the request still reaches run_tool, whose Cedar check says no.
        calls = refused
        roles = principal_of(state).roles
        events.append(
            status(
                Guard(),
                "plan",
                f"{[c.tool for c in calls]} not offered to roles {roles}; sent to the policy door to be decided",
            )
        )
    return {
        "node": "plan",
        "planned_tools": [c.model_dump(mode="json") for c in calls],
        "offered": offered,
        "events": events,
    }


def after_plan(state: TurnState) -> str:
    if not state["planned_tools"] and state["understood"]["intent"] in ("out_of_scope", "action"):
        return "abstain"
    return "act"


async def act(state: TurnState) -> dict[str, Any]:
    out, outcomes = await Researcher(_reg(), Approver()).research(state)
    if outcomes and not _evidence({**state, "chunks": out["chunks"], "facts": out["facts"]}):
        # A pure action turn: the write outcome IS the answer; there is nothing for the model to ground.
        reason: AnswerReason = next((r for _, r in outcomes if r != "action_done"), "action_done")
        ok = reason == "action_done"
        ans = Answer(
            text=" ".join(t for t, _ in outcomes),
            citations=[],
            confidence=1.0 if ok else 0.0,
            abstained=not ok,
            reason=reason,
            thread_id=state["thread_id"],
        )
        ran = [e["data"]["tool"] for e in out["events"] if e["type"] == "tool"]
        fin = await _finish(state, ans, "act", tools=ran, ok=ok)
        out = {**out, **fin, "events": [*out["events"], *fin["events"]]}
    return out


def after_act(state: TurnState) -> str:
    return END if state.get("answer") else "generate"


async def generate(state: TurnState) -> dict[str, Any]:
    writer = Writer(_gw())
    items = _evidence(state)
    if not items:  # no authorized evidence -> the model is never called
        return {
            "node": "generate",
            "draft": "",
            "events": [status(writer, "generate", "no evidence this reader may see; the model was not called")],
        }
    try:
        text, tokens = await writer.draft(state, items)
    except ModelRefused as exc:
        return {
            "node": "generate",
            "draft": "",
            "declined": True,
            "events": [status(writer, "generate", f"model declined: {exc}")],
        }
    budget = TurnBudget(**state["budget"])
    budget.charge(tokens=tokens)
    return {
        "node": "generate",
        "draft": text.strip(),
        "attempts": state["attempts"] + 1,
        "budget": asdict(budget),
        "events": [
            status(writer, "generate", f"evidence={len(items)} attempt={state['attempts'] + 1}"),
            _ev("token", text=text),
        ],
    }


def after_generate(state: TurnState) -> str:
    return "verify" if state["draft"] and state["draft"] != ABSTAIN_TEXT else "abstain"


async def verify(state: TurnState) -> dict[str, Any]:
    judge = Judge(_gw())
    try:
        v, tokens = await judge.verify(state, _evidence(state))
    except ModelRefused as exc:
        return {"node": "verify", "declined": True, "events": [status(judge, "verify", f"model declined: {exc}")]}
    budget = TurnBudget(**state["budget"])
    budget.charge(tokens=tokens)
    return {
        "node": "verify",
        "verification": v.model_dump(),
        "budget": asdict(budget),
        "events": [status(judge, "verify", f"grounded={v.grounded} confidence={v.confidence}")],
    }


def after_verify(state: TurnState) -> str:
    if state.get("declined"):
        return "abstain"
    if state["verification"]["grounded"]:
        return "answer"
    return "generate" if state["attempts"] < MAX_GENERATE_ATTEMPTS else "abstain"


async def answer(state: TurnState) -> dict[str, Any]:
    text, citations = number_citations(state["draft"], _evidence(state))
    v = Verification(**state["verification"])
    ans = Answer(
        text=text,
        citations=citations,
        confidence=v.confidence,
        reason="answered",
        verification=v,
        thread_id=state["thread_id"],
    )
    return await _finish(state, ans, "answer")


async def abstain(state: TurnState) -> dict[str, Any]:
    reason: AnswerReason
    if not state["policy"]["allow"]:
        reason = "policy_denied"
    elif state["understood"]["intent"] in ("out_of_scope", "action"):  # action: nothing this assistant can do
        reason = "out_of_scope"
    elif state.get("declined"):
        reason = "model_declined"
    elif not _evidence(state) or state["draft"] in ("", ABSTAIN_TEXT):  # nothing readable, or the Writer's sentinel
        reason = "no_relevant_evidence"
    else:
        reason = "not_grounded"
    v = Verification(**state["verification"]) if state.get("verification") else None
    ans = Answer(
        text=ABSTAIN_MESSAGES[reason],
        citations=[],
        confidence=0.0,
        abstained=True,
        reason=reason,
        verification=v,
        thread_id=state["thread_id"],
    )
    return await _finish(state, ans, "abstain")


# ---------- entry points (docs/CONTRACTS.md) ----------
