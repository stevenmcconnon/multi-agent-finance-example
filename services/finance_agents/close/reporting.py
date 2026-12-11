"""The close's two read-only projections of a run: the approval package the controller decides on, and the final report.

It owns how entries, balances and findings are laid out, and the status and reason of a finished run. It deliberately
changes nothing: it reads the state and the books it is handed and writes no ledger row, audit row or run log (the
`report` node in close/graph.py does that), and it calls no tool and no model.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..contracts import Principal
from ..guardrails.input import redact
from . import CLOSE_AGENT_VERSION, anomaly, checks
from .demo_data import books_source, demo_source
from .tools import BooksSource


def _books_source(state: Mapping[str, Any], source: BooksSource) -> dict[str, Any]:
    """`books_source` (demo or generated, with the seed) when the demo's own source served the books; an injected source
    (a test, an evaluation scenario, a deployment) adds nothing, as it cannot say where its books came from."""
    if source is not demo_source:
        return {}
    found = books_source(Principal(**state["principal"]), state["entity"], state["period"])
    return {"books_source": found} if found else {}


def package(state: Mapping[str, Any], source: BooksSource) -> dict[str, Any]:
    """What the controller sees at the `approve` interrupt. Balances are computed here, once; a client formats them."""
    findings = sorted(state["findings"], key=lambda f: f["id"])
    by_id = {f["id"]: f for f in findings}
    books = source(Principal(**state["principal"]), state["entity"], state["period"])
    earlier = state.get("posted_earlier", [])
    running = start = checks.apply_entries(books.trial_balance, [checks.JournalEntry(**e) for e in earlier])
    entries: list[dict[str, Any]] = []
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
        "posted_earlier": earlier,  # read-only history: never decided, and an id from it is refused by `decide`
        "accounts": {a: books.chart[a] for a in sorted(named) if a in books.chart},
        "trial_balance": {  # `before` already includes posted_earlier
            "before": {a: start[a] for a in touched_all},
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
        **_books_source(state, source),
    }


def final_report(state: Mapping[str, Any], source: BooksSource, stopped: str | None) -> tuple[dict[str, Any], Any]:
    """(the report, the books snapshot it read or None). `stopped`: why the run never reached approval, if not."""
    reason = (state.get("report") or {}).get("reason", "")
    status = stopped or ("open" if reason else "closed")
    if stopped == "failed":
        reason = "; ".join(state["errors"])
    elif stopped:
        reason = "a reconciliation does not prove"
    ok_ids = {p["id"] for p in state.get("posted", []) if p["ok"]}
    rejected = (state.get("decision") or {}).get("rejected", {})
    entries = [
        {
            **e,
            "status": "posted" if e["id"] in ok_ids else "draft",
            # free text a person typed: redacted as the feedback row and the run log redact it
            **({"rejection_note": redact(rejected[e["id"]])[0]} if e["id"] in rejected else {}),
        }
        for e in state.get("entries", [])
    ]
    earlier = state.get("posted_earlier", [])
    snapshot = None
    try:
        books = snapshot = source(Principal(**state["principal"]), state["entity"], state["period"])
        adjusted = checks.apply_entries(
            books.trial_balance,
            [checks.JournalEntry(**e) for e in [*earlier, *(e for e in entries if e["status"] == "posted")]],
        )
        before, accounts = books.trial_balance, books.chart
    except KeyError:
        adjusted, before, accounts = {}, {}, {}
    final = {
        "agent_version": CLOSE_AGENT_VERSION,
        "release": state.get("release"),
        "status": status,
        "reason": reason,
        "decided_by": (state.get("approver") or {}).get("user_id"),  # None until a person decides the package
        "entity": state["entity"],
        "period": state["period"],
        "findings": sorted(state.get("findings", []), key=lambda f: f["id"]),
        # The controller approved the package knowing these; a closed period still names what it carries.
        "carried_forward": [f["summary"] for f in state.get("findings", []) if f["treatment"] == "human"],
        "commentary": state.get("commentary", []),
        "entries": entries,
        "posted_earlier": earlier,
        "posted": state.get("posted", []),
        "accounts": accounts,
        "unadjusted_trial_balance": before,
        "adjusted_trial_balance": adjusted,
        "trial_balance_sums_to_zero": bool(adjusted) and sum(adjusted.values()) == 0,
        "errors": state.get("errors", []),
        **_books_source(state, source),
    }
    return final, snapshot
