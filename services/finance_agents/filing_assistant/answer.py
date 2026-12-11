"""How a filing turn ends: the reader's sentence per abstention reason, the `answer` audit row, the gateway notes.

Owns `ABSTAIN_MESSAGES` (what the reader is told when a turn does not answer, per `Answer.reason`), `abstain_reason`
(which reason a stopped turn gets), `finish` (the one place an `Answer` is audited and turned into its event) and
`notes` (what the gateway did instead of a model call). It deliberately owns no node and no routing (graph.py), no
citation numbering (citations.py) and no evidence (evidence.py).
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from ..authz import audit
from ..contracts import Answer, AnswerReason, ModelRole
from ..gateway import ABSTAIN_TEXT, take_notes
from .agents.plumbing import ev, principal_of
from .evidence import evidence
from .wiring import _gw

if TYPE_CHECKING:
    from .graph import TurnState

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


def notes() -> str:
    """Anything the gateway did instead of the model call this node asked for (a deterministic fallback after
    a model error), appended to the node's status message so the screen never claims a step that did not happen."""
    return "".join(f"; {n}" for n in take_notes())


def _model_name() -> str:
    gw = _gw()
    return getattr(gw, "model_name", None) or str(getattr(gw, "models", {}).get(ModelRole.generate, type(gw).__name__))


def abstain_reason(state: TurnState) -> AnswerReason:
    """Why a turn that did not answer stopped, most specific cause first."""
    if not state["policy"]["allow"]:
        return "policy_denied"
    if state["understood"]["intent"] in ("out_of_scope", "action"):  # action: nothing this assistant can do
        return "out_of_scope"
    if state.get("declined"):
        return "model_declined"
    if not evidence(state) or state["draft"] in ("", ABSTAIN_TEXT):  # nothing readable, or the Writer's sentinel
        return "no_relevant_evidence"
    return "not_grounded"


async def finish(state: TurnState, ans: Answer, node: str, **extra: Any) -> dict[str, Any]:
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
    return {"node": node, "answer": payload, "events": [ev("answer", **payload)]}
