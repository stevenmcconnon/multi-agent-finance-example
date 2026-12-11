"""How a demo month is put together: `assemble` derives a month's trial balance from its parts, so every committed
(demo_months.py, demo_retail.py, demo_labs.py) and generated (generated_months.py) month balances and ties by
construction; `lines` writes cash lines and `invoice` one payable.

The trial balance: cash is the opening plus the books' cash lines, payables the posted invoices, prepaid its schedule,
income and expense the month's activity, and equity the balancing figure. The bank statement opens at the books'
opening. It deliberately holds no month and no check (checks.py).

Three derivations, each with its reason and the limit it implies:

    equity ("3000") = -(sum of every other balance)
        reason: the month balances by construction.
        limit: equity is never an independent figure, so a wrong part is absorbed there, not flagged.
    income and expense balance = the month's `activity`, not year to date
        reason: the pinned month's books read this way.
        limit: a December closing entry closes December only.
    bank_opening_cents = book_opening_cents
        reason: no reconciling item carries over from the month before.
        limit: last month's uncleared items never show up in this month's reconciliation.

shortcut: each bank statement opens at the books' opening, because the books carry no reconciling item from the month
    before (the checks.py `reconcile_bank` shortcut); upgrade with that shortcut.
shortcut: a month's income and expense balances are that month's activity, as in the pinned month, so a December's
    closing entry closes December; upgrade to year-to-date balances when the books are read from a ledger.
"""

from __future__ import annotations

import datetime as dt

from . import books as bk
from .books import Books, CashLine, ExpenseLine, Invoice, PrepaidItem

CHART = bk.demo_books().chart  # the pinned month's chart; a year-end adds retained earnings
Row = tuple[int, int, str | None, str]  # (day, signed cents, reference, memo)


def assemble(
    entity: str,
    period: str,
    *,
    opening_cents: int,
    book_cash: list[CashLine],
    bank_lines: list[CashLine],
    payables: list[Invoice],
    expense_detail: list[ExpenseLine],
    activity: dict[str, int],
    prior_activity: dict[str, int],
    receivables_cents: int,
    prepaid_schedule: list[PrepaidItem] | None = None,
) -> Books:
    """A month whose trial balance is derived from its parts, so it balances and ties by construction."""
    schedule = prepaid_schedule or []
    year_end = int(period[5:7]) == bk.FISCAL_YEAR_END_MONTH
    tb = {
        bk.CASH: opening_cents + sum(x.amount_cents for x in book_cash),
        "1200": receivables_cents,
        bk.PREPAID: sum(i.remaining_cents for i in schedule),
        bk.PAYABLES: -sum(i.amount_cents for i in payables if i.posted_to_gl),
        **({bk.RETAINED_EARNINGS: 0} if year_end else {}),
        **activity,
    }
    tb["3000"] = -sum(tb.values())  # equity balances the month
    chart = {**CHART, **({bk.RETAINED_EARNINGS: "Retained earnings"} if year_end else {})}
    return Books(
        entity=entity,
        period=period,
        chart=dict(sorted(chart.items())),
        trial_balance=dict(sorted(tb.items())),
        activity=activity,
        prior_activity=prior_activity,
        book_opening_cents=opening_cents,
        book_cash=book_cash,
        bank_opening_cents=opening_cents,
        bank_lines=bank_lines,
        payables=payables,
        expense_detail=expense_detail,
        prepaid_schedule=schedule,
    )


def lines(period: str, rows: list[Row]) -> list[CashLine]:
    year, month = int(period[:4]), int(period[5:7])
    return [CashLine(date=dt.date(year, month, d), amount_cents=c, ref=r, memo=m) for d, c, r, m in rows]


def invoice(period: str, day: int, number: str, vendor: str, cents: int, account: str, posted: bool = True) -> Invoice:
    date = dt.date(int(period[:4]), int(period[5:7]), day)
    return Invoice(
        number=number, vendor=vendor, date=date, amount_cents=cents, expense_account=account, posted_to_gl=posted
    )
