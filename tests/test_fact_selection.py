"""select_facts and the comparison helpers: pure functions, table-driven."""

from __future__ import annotations

from datetime import date

import pytest
from finance_agents.filing_assistant.agents.fact_selection import (
    change_expressions,
    change_line,
    comparison_pair,
    select_facts,
)


def fact(year: int, value: float = 100.0, concept: str = "Revenues", fy: int = 2025, entity: str = "AAPL") -> dict:
    """A fact; `fy` is the FILING's year and is the same on every row of one filing, so it must never decide."""
    return {
        "entity": entity,
        "concept": concept,
        "period_end": date(year, 9, 30),
        "value": value,
        "unit": "USD",
        "provenance": {"fy": fy},
    }


F23, F24, F25 = fact(2023, 1), fact(2024, 2), fact(2025, 3)


@pytest.mark.parametrize(
    ("facts", "hint", "expected"),
    [
        ([F23, F24, F25], None, [F25]),  # no year named: the latest period
        ([F23, F24, F25], "2024", [F24]),  # a named year
        ([F23, F24, F25], "2023,2025", [F23, F25]),  # several named years
        ([F23, F24], "1999", [F23, F24]),  # a year no fact has changes nothing
        ([F25, dict(F25)], None, [F25]),  # a repeat of entity, concept, period and value
        ([F25, dict(F25)], "2025", [F25]),
        ([fact(2025, 3), fact(2025, 4)], "2025", [fact(2025, 3), fact(2025, 4)]),  # different values both stay
        (
            [fact(2024, 1, "Revenues"), fact(2025, 2, "RevenueFromContractWithCustomerExcludingAssessedTax")],
            None,
            [fact(2025, 2, "RevenueFromContractWithCustomerExcludingAssessedTax")],
        ),  # one label, the later period
        ([F25, fact(2024, 9, entity="MSFT")], None, [F25, fact(2024, 9, entity="MSFT")]),  # per entity
        ([fact(2023, fy=2025), fact(2024, fy=2025)], "2023", [fact(2023, fy=2025)]),  # period_end, not fy, decides
        ([], None, []),
    ],
)
def test_select_facts(facts, hint, expected):
    assert select_facts(facts, hint) == expected


@pytest.mark.parametrize(
    ("facts", "pair"),
    [
        ([F25, F24], (F24, F25)),  # ordered by period end
        ([F23, F25], (F23, F25)),
        ([F24], None),  # one fact
        ([F23, F24, F25], None),  # three facts
        ([F25, dict(F25)], None),  # one period twice
        ([F25, fact(2024, concept="NetIncomeLoss")], None),  # two concepts
        ([F25, {**F24, "unit": "shares"}], None),  # two units
    ],
)
def test_comparison_pair(facts, pair):
    assert comparison_pair(facts) == pair


def test_change_expressions_and_line():
    old, new = fact(2024, 200.0), fact(2025, 250.0)
    assert change_expressions(old, new) == ["250.0 - 200.0", "(250.0 - 200.0) / 200.0 * 100"]
    line = change_line(old, new, 50.0, 25.0)
    assert "AAPL" in line and "(+25.0%)" in line and line.endswith("computed by the calculator tool.")


@pytest.mark.parametrize(
    ("before", "after", "expressions", "percent", "tail"),
    [
        (0.0, 100.0, ["100.0 - 0.0"], None, "(percentage change is undefined from zero)"),  # zero -> positive
        (0.0, -40.0, ["-40.0 - 0.0"], None, "(percentage change is undefined from zero)"),  # zero -> negative
        (0.0, 0.0, ["0.0 - 0.0"], None, "(percentage change is undefined from zero)"),  # zero -> zero
        (
            -50.0,
            50.0,
            ["50.0 - -50.0", "(50.0 - -50.0) / 50.0 * 100"],
            200.0,
            "(+200.0%)",
        ),  # a negative start divides by |a|
    ],
)
def test_a_zero_earlier_value_asks_only_for_the_difference(before, after, expressions, percent, tail):
    old, new = fact(2024, before), fact(2025, after)
    assert change_expressions(old, new) == expressions
    line = change_line(old, new, after - before, percent)
    assert tail in line and line.endswith("computed by the calculator tool.")
    assert "%" not in line or percent is not None
