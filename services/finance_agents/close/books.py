"""The books a close runs on: typed records, and the pinned demo month every test and scenario starts from.

Money is integer cents everywhere (a float cannot hold 0.10 exactly, and a reconciliation must prove to the
cent). Trial-balance amounts are signed: a debit balance is positive, a credit balance negative, so a
balanced trial balance sums to zero.

In production: these records come from the accounting system's API (general ledger, bank feed, payables).
In this demo: one pinned month for one entity, built in code, because the close must run with the stack down
    and its planted exceptions must be the same on every machine.

The planted exceptions in `demo_books()` (the answer key is evals/close/datasets/close_scenarios.jsonl):
  bank fee           $35.00 on the statement, not in the books          -> journal entry
  outstanding check  CHK-302 $1,200.00 in the books, not yet cleared    -> timing, no entry
  deposit in transit DEP-103 $4,500.00 in the books on the last day     -> timing, no entry
  transposition      CHK-301 booked $1,530.00, cleared at $1,350.00     -> a person decides
  unposted invoice   INV-881 $2,400.00 in payables, not in the ledger   -> journal entry
  annual license     $3,600.00 for 12 months expensed in one month      -> reclass 11 months to prepaid
"""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, Field

PERIOD_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"

CASH, PREPAID, PAYABLES = "1000", "1400", "2000"
BANK_FEES = "6900"
RETAINED_EARNINGS = "3100"  # where a year's profit or loss lands when its income and expense accounts are closed
FISCAL_YEAR_END_MONTH = 12  # the default; a `Books` names its own


def account_type(account: str) -> str:
    """The account's type from its number: 1 asset, 2 liability, 3 equity, 4 revenue, 5 to 9 expense.
    shortcut: the chart carries names only and this reads the number, as the demo chart is numbered; upgrade to a
    type on each chart row when a customer's numbering differs."""
    return {"1": "asset", "2": "liability", "3": "equity", "4": "revenue"}.get(account[:1], "expense")


class CashLine(BaseModel):
    """One movement of cash, in the books or on the bank statement. Positive = money in."""

    date: dt.date
    amount_cents: int
    ref: str | None = None  # check / transfer / deposit reference; the bank's own charges have none
    memo: str = ""


class Invoice(BaseModel):
    """One open payable in the payables subledger."""

    number: str
    vendor: str
    date: dt.date
    amount_cents: int
    expense_account: str
    posted_to_gl: bool = True  # False: entered in payables after the ledger cutoff


class ExpenseLine(BaseModel):
    """One expense posting with the service period it pays for, when the document states one."""

    account: str
    date: dt.date
    amount_cents: int
    memo: str
    service_start: dt.date | None = None
    service_end: dt.date | None = None


class PrepaidItem(BaseModel):
    """One line of the prepaid schedule: what is still on the balance sheet and until when it pays for service."""

    memo: str
    remaining_cents: int
    expense_account: str  # where it is charged when its service has run
    service_end: dt.date


class Books(BaseModel):
    entity: str
    period: str = Field(pattern=PERIOD_PATTERN)
    chart: dict[str, str]  # account number -> name
    trial_balance: dict[str, int]  # unadjusted, signed cents
    activity: dict[str, int]  # this month's income-statement movement per account
    prior_activity: dict[str, int]  # last month's, for the variance review
    book_opening_cents: int
    book_cash: list[CashLine]
    bank_opening_cents: int
    bank_lines: list[CashLine]
    payables: list[Invoice]
    expense_detail: list[ExpenseLine]
    fiscal_year_end_month: int = Field(default=FISCAL_YEAR_END_MONTH, ge=1, le=12)
    prepaid_schedule: list[PrepaidItem] = []  # only read at a fiscal year-end (checks.elapsed_prepaids)


def _d(day: int) -> dt.date:
    return dt.date(2026, 11, day)


def demo_books() -> Books:
    """Acme US, November 2026. A fresh copy on every call, so a scenario can change it freely."""
    return Books(
        entity="acme-us",
        period="2026-11",
        chart={
            "1000": "Cash",
            "1200": "Accounts receivable",
            "1400": "Prepaid expenses",
            "2000": "Accounts payable",
            "3000": "Equity",
            "4000": "Revenue",
            "6000": "Rent expense",
            "6100": "Software expense",
            "6200": "Professional fees",
            "6900": "Bank fees",
        },
        trial_balance={
            "1000": 6_417_000,
            "1200": 1_500_000,
            "1400": 0,
            "2000": -940_000,
            "3000": -5_337_000,
            "4000": -3_000_000,
            "6000": 400_000,
            "6100": 810_000,
            "6200": 150_000,
            "6900": 0,
        },
        activity={"4000": -3_000_000, "6000": 400_000, "6100": 810_000, "6200": 150_000, "6900": 0},
        prior_activity={"4000": -2_850_000, "6000": 400_000, "6100": 500_000, "6200": 140_000, "6900": 0},
        book_opening_cents=5_000_000,
        book_cash=[
            CashLine(date=_d(3), amount_cents=1_200_000, ref="DEP-101", memo="Customer payments"),
            CashLine(date=_d(4), amount_cents=-360_000, ref="ACH-201", memo="Draftline annual design license"),
            CashLine(date=_d(10), amount_cents=-400_000, ref="ACH-202", memo="Office rent"),
            CashLine(date=_d(14), amount_cents=-153_000, ref="CHK-301", memo="Baker Supply"),
            CashLine(date=_d(20), amount_cents=800_000, ref="DEP-102", memo="Customer payments"),
            CashLine(date=_d(26), amount_cents=-120_000, ref="CHK-302", memo="Harbor Print"),
            CashLine(date=_d(30), amount_cents=450_000, ref="DEP-103", memo="Customer payments"),
        ],
        bank_opening_cents=5_000_000,
        bank_lines=[
            CashLine(date=_d(3), amount_cents=1_200_000, ref="DEP-101", memo="Deposit"),
            CashLine(date=_d(5), amount_cents=-360_000, ref="ACH-201", memo="ACH Draftline"),
            CashLine(date=_d(10), amount_cents=-400_000, ref="ACH-202", memo="ACH rent"),
            CashLine(date=_d(17), amount_cents=-135_000, ref="CHK-301", memo="Check 301"),
            CashLine(date=_d(21), amount_cents=800_000, ref="DEP-102", memo="Deposit"),
            CashLine(date=_d(30), amount_cents=-3_500, ref=None, memo="Monthly service fee"),
        ],
        payables=[
            Invoice(number="INV-870", vendor="Baker Supply", date=_d(6), amount_cents=500_000, expense_account="6000"),
            Invoice(number="INV-875", vendor="Cloudhost", date=_d(15), amount_cents=440_000, expense_account="6100"),
            Invoice(
                number="INV-881",
                vendor="Dunn & Co",
                date=_d(28),
                amount_cents=240_000,
                expense_account="6200",
                posted_to_gl=False,
            ),
        ],
        expense_detail=[
            ExpenseLine(account="6100", date=_d(15), amount_cents=440_000, memo="Cloudhost hosting for November"),
            ExpenseLine(
                account="6100",
                date=_d(4),
                amount_cents=360_000,
                memo="Draftline annual design license",
                service_start=dt.date(2026, 11, 1),
                service_end=dt.date(2027, 10, 31),
            ),
            ExpenseLine(account="6100", date=_d(22), amount_cents=10_000, memo="Domain renewals"),
        ],
    )
