"""Scenario books for the close evals: one clean month, and named mutations that each plant one exception.

A dataset row says `base` (`clean` or `demo`) and a list of `mutations` (`{"name": ..., **params}`); `build()`
applies them in order and returns a fresh `Books`. Every mutation changes only the side of the books that makes
the exception visible, so the trial balance stays balanced and a scenario's expected result is a few lines of
accounting, not a simulation.

In production: scenarios are cut from real, anonymized closes and from controller rejections.
In this demo: they are built from the pinned demo month in code, because the evals must run offline with no
    customer data.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from finance_agents.close import books as bk
from finance_agents.close.books import Books, CashLine, Invoice, PrepaidItem


def clean_month() -> Books:
    """The demo month with its six planted exceptions removed: it reconciles, ties out, has no flagged variance."""
    b = bk.demo_books()
    b.bank_lines = [x for x in b.bank_lines if x.ref or "fee" not in x.memo.lower()]  # no bank fee
    for x in b.bank_lines:
        if x.ref == "CHK-301":
            x.amount_cents = -153_000  # cleared at the amount booked
    b.bank_lines += [  # CHK-302 and DEP-103 cleared, so nothing is in transit
        CashLine(date=date(2026, 11, 29), amount_cents=-120_000, ref="CHK-302", memo="Check 302"),
        CashLine(date=date(2026, 11, 30), amount_cents=450_000, ref="DEP-103", memo="Deposit"),
    ]
    b.payables = [i for i in b.payables if i.posted_to_gl]  # open payables = the ledger's 9,400.00
    b.expense_detail = [x.model_copy(update={"service_start": None, "service_end": None}) for x in b.expense_detail]
    b.prior_activity["6100"] = b.activity["6100"]  # software expense did not move
    return b


def _line(b: Books, ref: str) -> CashLine:
    return next(x for x in b.bank_lines if x.ref == ref)


def add_bank_line(b: Books, *, date: str, cents: int, memo: str, ref: str | None = None) -> None:
    b.bank_lines.append(CashLine(date=date, amount_cents=cents, ref=ref, memo=memo))  # type: ignore[arg-type]


def drop_bank_line(b: Books, *, ref: str) -> None:
    b.bank_lines.remove(_line(b, ref))


def set_bank_amount(b: Books, *, ref: str, cents: int) -> None:
    _line(b, ref).amount_cents = cents


def shift_bank_opening(b: Books, *, cents: int) -> None:
    b.bank_opening_cents += cents


def add_unposted_invoice(b: Books, *, number: str, vendor: str, cents: int, expense_account: str) -> None:
    b.payables.append(
        Invoice(
            number=number,
            vendor=vendor,
            date=date(2026, 11, 28),
            amount_cents=cents,
            expense_account=expense_account,
            posted_to_gl=False,
        )
    )


def set_service_period(b: Books, *, memo: str, start: str, end: str) -> None:
    line = next(x for x in b.expense_detail if x.memo == memo)
    line.service_start, line.service_end = date.fromisoformat(start), date.fromisoformat(end)


def set_expense_memo(b: Books, *, memo: str, new_memo: str) -> None:
    next(x for x in b.expense_detail if x.memo == memo).memo = new_memo


def shift_prior_activity(b: Books, *, account: str, cents: int) -> None:
    b.prior_activity[account] += cents  # makes the account's month-on-month change a flagged variance


def shift_payables_ledger(b: Books, *, cents: int) -> None:
    """The payables control account is `cents` more credit than the subledger supports; equity takes the other side."""
    b.trial_balance[bk.PAYABLES] -= cents
    b.trial_balance["3000"] += cents


def shift_ledger_cash(b: Books, *, cents: int) -> None:
    """Ledger cash is `cents` more than the books' cash lines support; equity takes the other side."""
    b.trial_balance[bk.CASH] += cents
    b.trial_balance["3000"] -= cents


def shift_trial_balance(b: Books, *, account: str, cents: int) -> None:
    b.trial_balance[account] += cents  # one-sided on purpose: the trial balance no longer sums to zero


def set_year_end(b: Books, *, month: int, period: str | None = None) -> None:
    """Make the books a fiscal year-end: `month` is the entity's year-end month (an entity with a November year-end
    closes in the pinned month; `period` moves the books to December). Retained earnings starts at zero."""
    b.fiscal_year_end_month = month
    if period:
        b.period = period
    b.chart[bk.RETAINED_EARNINGS] = "Retained earnings"
    b.trial_balance[bk.RETAINED_EARNINGS] = 0


def add_prepaid_item(b: Books, *, memo: str, cents: int, expense_account: str, service_end: str) -> None:
    """A prepaid balance of `cents` on the schedule; equity takes the other side, as in `shift_ledger_cash`."""
    b.prepaid_schedule.append(
        PrepaidItem(
            memo=memo,
            remaining_cents=cents,
            expense_account=expense_account,
            service_end=date.fromisoformat(service_end),
        )
    )
    b.trial_balance[bk.PREPAID] += cents
    b.trial_balance["3000"] -= cents


MUTATIONS = {
    f.__name__: f
    for f in (
        add_bank_line,
        drop_bank_line,
        set_bank_amount,
        shift_bank_opening,
        add_unposted_invoice,
        set_service_period,
        set_expense_memo,
        shift_prior_activity,
        shift_payables_ledger,
        shift_ledger_cash,
        shift_trial_balance,
        set_year_end,
        add_prepaid_item,
    )
}


def build(row: dict[str, Any]) -> Books:
    b = bk.demo_books() if row["base"] == "demo" else clean_month()
    for m in row.get("mutations", []):
        MUTATIONS[m["name"]](b, **{k: v for k, v in m.items() if k != "name"})
    return b


def load_cases(name: str) -> list[dict[str, Any]]:
    """The rows of a dataset file under evals/close/datasets."""
    with (Path(__file__).resolve().parent / "datasets" / name).open() as fh:
        return [json.loads(line) for line in fh if line.strip()]
