"""The feedback loop: a controller's rejection becomes a candidate regression case.

Raw rejections land here, with the entry and the controller's note. A person reads them and promotes one into
evals/close/datasets/close_scenarios.jsonl with the behaviour expected next time; the scenario suite then holds it.
Nothing is promoted automatically: a rejection may be the controller's mistake.

In production: the rejection is written to the `eval_records` table, next to the traces it came from.
In this demo: it is appended to a local file, because the demo runs with the database down.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..contracts import Principal
from ..guardrails.input import redact
from . import memory

log = logging.getLogger(__name__)

FEEDBACK_FILE = Path("data/close_feedback.jsonl")


async def record_rejection(principal: Principal, entry: dict[str, Any], note: str, thread_id: str) -> None:
    row = {
        "at": datetime.now(UTC).isoformat(),
        "org": principal.org_slug,
        "entity": entry["entity"],
        "period": entry["period"],
        "entry_id": entry["id"],
        "source": entry["source"],
        "lines": entry["lines"],
        "note": redact(note)[0],  # free text typed by a person: no card, SSN, e-mail or phone is stored
        "rejected_by": principal.user_id,
        "thread_id": thread_id,
    }
    FEEDBACK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with FEEDBACK_FILE.open("a") as f:
        f.write(json.dumps(row) + "\n")


async def record_decision(approver: Principal, state: Any, posted: list[dict[str, Any]]) -> None:
    """What the controller's decision teaches the NEXT close (close/memory/): each rejection with its note, each entry
    that was approved and posted, and, when nothing was rejected and everything posted, the explanations in the package.
    Called by `post`, whose approver principal is the person who decided; the preparer's own decision, a non-controller
    and a failed memory write are all skipped without breaking the close. Never read back into a decision: memory only
    labels. A rejection note that reads like a rule is stored as a note; a person promotes rules (as for evals)."""
    prepared_by, thread = state["principal"]["user_id"], state["thread_id"]
    if not memory.is_controller_decision(approver, prepared_by):
        return
    findings = {f["id"]: f for f in state.get("findings", [])}
    entries = {e["id"]: e for e in state.get("entries", [])}
    ok = {p["id"] for p in posted if p["ok"]}
    rejected = state.get("decision", {}).get("rejected", {})
    try:
        for entry_id in sorted(ok | set(rejected)):
            if entry_id not in entries or entries[entry_id]["source"] not in findings:
                continue
            e = entries[entry_id]
            pattern = memory.pattern_of(e, findings[e["source"]])
            is_rejected = entry_id in rejected
            value = memory.decision_value(pattern, state["period"], entry_id, rejected.get(entry_id, ""))
            tail = f"{state['period']}|{entry_id}"
            namespace = memory.REJECTION if is_rejected else memory.APPROVAL
            await memory.remember(approver, prepared_by, thread, state["entity"], namespace, pattern.key, tail, value)
        if not rejected and all(p["ok"] for p in posted):
            for c in state.get("commentary", []):
                f = findings.get(f"variance:{c['account']}:{state['period']}")
                if c["grounded"] and f:
                    x = memory.Explanation(
                        period=state["period"],
                        account=c["account"],
                        name=f["evidence"]["variance"]["name"],
                        text=memory.mask_figures(c["text"]),
                    )
                    await memory.remember(
                        approver,
                        prepared_by,
                        thread,
                        state["entity"],
                        memory.EXPLANATION,
                        c["account"],
                        state["period"],
                        x,
                    )
    except Exception as exc:  # a memory that cannot be written is a missing label next month, never a failed close
        log.warning("close memory not written: %s", type(exc).__name__)
