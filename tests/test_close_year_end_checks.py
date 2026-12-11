"""Year-end closing arithmetic on plain trial balances: no ledger, no graph, no tools
(close/year_end.py, close/checks.py, docs/CLOSE.md section 18).

The answer keys are written by hand from the pinned books, not copied from a run. Clean December, in cents:
  revenue 4000      -3,000,000   (a credit)
  rent 6000            400,000
  software 6100        810,000
  professional 6200    150,000
  expenses            1,360,000  ->  net result 3,000,000 - 1,360,000 = 1,640,000 profit.
The closing entry debits revenue 3,000,000 and credits each expense, then credits retained earnings 1,640,000.
"""

from __future__ import annotations

import random

from close_year_end_helpers import PERIOD, RE, december
from finance_agents.close import books as bk
from finance_agents.close import checks


def test_closing_entry_for_clean_december():
    got = checks.closing_entry_lines(december().trial_balance)
    assert sorted((x.account, x.debit_cents, x.credit_cents) for x in got) == [
        ("3100", 0, 1_640_000),
        ("4000", 3_000_000, 0),
        ("6000", 0, 400_000),
        ("6100", 0, 810_000),
        ("6200", 0, 150_000),
    ]


def test_a_loss_debits_retained_earnings():
    # revenue 1,000 credit, expenses 3,000 debit: the year lost 2,000
    tb = {"4000": -100_000, "6000": 300_000, "1000": -200_000}
    got = {x.account: (x.debit_cents, x.credit_cents) for x in checks.closing_entry_lines(tb)}
    assert got == {"4000": (100_000, 0), "6000": (0, 300_000), RE: (200_000, 0)}


def test_nothing_to_close_is_no_entry():
    assert checks.closing_entry_lines({"1000": 5, "2000": -5}) == []
    assert checks.closing_entry_lines({"4000": -100, "6000": 100}) != []  # a break-even year still clears its accounts
    assert [x.account for x in checks.closing_entry_lines({"4000": -100, "6000": 100})] == ["4000", "6000"]


def test_closing_entry_balances_and_zeroes_the_income_statement_for_any_books():
    rng = random.Random(7)
    for _ in range(200):
        tb = {
            a: rng.randint(-5_000_000, 5_000_000)
            for a in ("1000", "2000", "3000", "4000", "4100", "6000", "6100", "6900")
        }
        entry = checks.JournalEntry(
            id="x", entity="e", period=PERIOD, memo="m", source="s", lines=checks.closing_entry_lines(tb)
        )
        if entry.lines:
            assert sum(x.debit_cents for x in entry.lines) == sum(x.credit_cents for x in entry.lines)
            assert not checks.income_statement_balances(checks.apply_entries(tb, [entry]))
            assert sum(checks.apply_entries(tb, [entry]).values()) == sum(
                tb.values()
            )  # the whole trial balance is unmoved


def test_account_types_follow_the_chart_numbering():
    assert [bk.account_type(a) for a in ("1000", "2000", "3100", "4000", "6900")] == [
        "asset",
        "liability",
        "equity",
        "revenue",
        "expense",
    ]


def test_elapsed_prepaids():
    def item(end: str, cents: int = 100) -> bk.PrepaidItem:
        return bk.PrepaidItem(
            memo=end, remaining_cents=cents, expense_account="6200", service_end=bk.dt.date.fromisoformat(end)
        )

    schedule = [item("2026-12-31"), item("2026-12-01"), item("2026-01-31"), item("2027-01-01"), item("2026-12-31", 0)]
    assert [i.memo for i in checks.elapsed_prepaids(schedule, PERIOD)] == ["2026-12-31", "2026-12-01", "2026-01-31"]
