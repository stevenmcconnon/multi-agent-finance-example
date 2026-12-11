"""The Researcher's product, what a model may see: XBRL facts written as sentences, then retrieved chunks, each with its
citation, and the figure formatting those sentences use.

It deliberately runs no tool and calls no model (filing_assistant/agents/researcher.py runs the tools), and it knows
nothing of the reader's markers in a finished answer (filing_assistant/citations.py).
"""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Any

from ..contracts import Citation

if TYPE_CHECKING:
    from .graph import TurnState

CONCEPT_LABELS = {
    "Revenues": "revenue",
    "RevenueFromContractWithCustomerExcludingAssessedTax": "revenue",
    "NetIncomeLoss": "net income",
    "Assets": "total assets",
    "Liabilities": "total liabilities",
    "StockholdersEquity": "stockholders' equity",
    "EarningsPerShareDiluted": "diluted earnings per share",
    "CashAndCashEquivalentsAtCarryingValue": "cash and cash equivalents",
}


def _money(value: float, unit: str, sign: str = "") -> str:
    """A figure a person can read: USD in billions/millions, per-share values in dollars and cents, any other
    unit as the raw value and unit. `sign="+"` prints an explicit plus (for a change)."""
    mark = "-" if value < 0 else sign
    if unit == "USD":
        for size, word in ((1e9, "billion"), (1e6, "million")):
            if abs(value) >= size:
                return f"{mark}${abs(value) / size:,.2f} {word}"
    if unit in ("USD", "USD/shares"):
        return f"{mark}${abs(value):,.2f}"
    return f"{mark}{abs(value):,.2f} {unit}"


def _period(f: dict[str, Any]) -> str:
    """A year-long duration reads "the fiscal year ended 2026-09-26"; a balance-sheet instant is the bare date."""
    end, start = f.get("period_end"), f.get("period_start")
    if not start or not end:
        return str(end or "an unstated date")
    days = (date.fromisoformat(str(end)[:10]) - date.fromisoformat(str(start)[:10])).days
    return f"the fiscal year ended {end}" if days > 350 else f"the period {start} to {end}"


def fact_line(f: dict[str, Any]) -> str:
    """One XBRL fact as a sentence: readable figure first, the exact value and the concept in brackets."""
    value, unit = float(f["value"]), f["unit"]
    label = CONCEPT_LABELS.get(f["concept"], f["concept"])
    when = f"for {_period(f)}" if f.get("period_start") else f"as of {_period(f)}"
    exact = f"{value:,.0f}" if value.is_integer() else f"{value:,}"
    figure = f"{_money(value, unit)} ({unit} {exact}; " if unit in ("USD", "USD/shares") else f"{exact} {unit} ("
    return f"{f['entity']} {label} {when}: {figure}XBRL concept {f['concept']})."


def evidence(state: TurnState) -> list[tuple[str, Citation]]:
    """The Researcher's product, what the model may see: facts first (the exact number with its source row, then
    any change the calculator computed from them), then retrieved chunks, each with its citation. Nothing else."""
    items: list[tuple[str, Citation]] = []
    for f in state.get("facts", []):
        prov = f.get("provenance") or {}
        text = f.get("line") or fact_line(f)
        # The period is the fact's own: the `fy` in the provenance is the FILING's year, the same on every row.
        when = f"period ended {f['period_end']}" if f.get("period_start") else f"as of {f['period_end']}"
        items.append(
            (
                text,
                Citation(
                    document_id=f["document_id"],
                    title=prov.get("title") or None,
                    uri=str(prov.get("uri", "")),
                    section=(
                        "Calculator: derived from the two facts above"
                        if f.get("line")
                        else f"XBRL fact {f['concept']}, {when}"
                    ),
                    version=prov.get("version") or prov.get("accn") or None,
                    snippet=text,
                ),
            )
        )
    for c in state.get("chunks", []):
        items.append(
            (
                c["content"],
                Citation(
                    document_id=c["document_id"],
                    chunk_id=c["id"],
                    title=c.get("title"),
                    uri=c.get("uri") or "",
                    section=c.get("section"),
                    version=c.get("version"),
                    snippet=c["content"][:200],
                ),
            )
        )
    return items
