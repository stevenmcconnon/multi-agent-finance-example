"""Which structured facts answer a numeric question, and how two of them compare.

Owns `select_facts` (repeats, named years, latest period), `comparison_pair` (is this a two-period comparison of one
concept), `change_expressions` (the calculator inputs: two, or one from zero) and `change_line` (the sentence). It
deliberately runs no tool and calls no model: the calculator step itself (budget, door, events) belongs to
researcher.py.

`select_facts` examples (the fiscal year is the year `period_end` falls in):

  facts (one concept)            period_hint    kept
  2023, 2024, 2025               None           2025 only (a question naming no year gets the latest period)
  2023, 2024, 2025               "2024"         2024
  2023, 2024, 2025               "2023,2025"    2023 and 2025
  2023, 2024                     "1999"         both (a year no fact has changes nothing)
  2025 twice (same value)        None           one row (a repeat of entity, concept, period and value)
  Revenues and RevenueFromContract...  None     one row, the later period (two XBRL concepts, one label)

Why `period_end` and not EDGAR's `fy`: `fy` in the provenance is the fiscal year of the FILING, so every row of a
fiscal-2026 10-K says 2026, including the two prior years it reports. Only the date the period ENDS tells a filing's
three years apart.
"""

from __future__ import annotations

from typing import Any

from ..evidence import CONCEPT_LABELS, _money, _period


def select_facts(facts: list[dict[str, Any]], period_hint: str | None) -> list[dict[str, Any]]:
    """Drop repeats, then keep the years the question named (all when none match), or each concept's latest period."""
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


def comparison_pair(facts: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """(older, newer) when exactly two facts are one (entity, concept, unit) at two different period ends."""
    if (
        len(facts) != 2
        or len({(f["entity"], f["concept"], f["unit"]) for f in facts}) != 1
        or facts[0]["period_end"] == facts[1]["period_end"]
    ):
        return None
    old, new = sorted(facts, key=lambda f: str(f["period_end"]))
    return old, new


def change_expressions(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """The difference and the percent change, as the calculator tool takes them; from zero, the difference alone
    (a percentage of zero divides by zero and would throw away the valid difference)."""
    a, b = float(old["value"]), float(new["value"])
    difference = f"{b!r} - {a!r}"
    return [difference] if a == 0 else [difference, f"({b!r} - {a!r}) / {abs(a)!r} * 100"]


def change_line(old: dict[str, Any], new: dict[str, Any], difference: float, percent: float | None) -> str:
    """`percent` is None when the earlier value was zero."""
    label = CONCEPT_LABELS.get(new["concept"], new["concept"])
    shown = "percentage change is undefined from zero" if percent is None else f"{percent:+.1f}%"
    return (
        f"Change in {new['entity']} {label} from {_period(old)} to {new['period_end']}: "
        f"{_money(difference, new['unit'], '+')} ({shown}), computed by the calculator tool."
    )
