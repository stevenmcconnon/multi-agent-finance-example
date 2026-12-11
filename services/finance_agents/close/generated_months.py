"""SYNTHETIC books made on demand for any month from 2025-01 to 2027-12: `generate_books`, `planted_items`, `seed_for`.

Every figure here comes from a seeded generator; none describes real books. The seed is the first 16 hexadecimal
digits of SHA-256 over "organization:entity:period" (hashlib, never Python's salted `hash`), so the same request gives
the same books on any machine and in any process.

A month is a balanced base (revenue, rent, software, professional fees, a bank service fee already booked, every cash
line cleared at the bank) plus up to three planted items the checks understand, or none at all (about one month in
seven): a bank fee not yet booked, a check not yet cleared, a deposit in transit, an invoice missing from the ledger,
an annual payment expensed in one month, and an amount the bank cleared differently (a person investigates). A
December also has a fiscal year-end and, half the time, a prepaid whose service has ended. No item is a blocker, so
every generated month can close. Each income and expense balance stays non-zero after the month's entries, so a
December's closing entry names every account an earlier month of the year posted to (close/ledger.py's order rule).

What each planted item changes in the books, and what the checks make of it (the finding kinds come from
close/agents/reconciler.py and analyst.py; tests/test_close_generated_months.py asserts the same mapping):

    item                 book fields it changes                          finding kind        treatment, level
    bank_fee             bank_lines: one wire-fee debit                  bank_fee            entry, confirm
    outstanding_check    book_cash: a check the bank never shows         outstanding_check   timing, info
    deposit_in_transit   book_cash: a deposit the bank never shows       deposit_in_transit  timing, info
    amount_difference    book_cash and bank_lines: same ref, amounts     amount_mismatch     human, confirm
                         differ by a multiple of 9
    unposted_invoice     payables: an invoice with posted_to_gl False    unposted_invoice    entry, confirm
    prepaid_annual       book_cash, bank_lines, expense_detail (with     prepaid_reclass     entry, confirm
                         service dates) and activity["6100"]
    elapsed_prepaid      prepaid_schedule (December only)                elapsed_prepaid     entry, confirm

The generator below builds in the order: seed draws, the balanced base, then one branch per planted item, then
`assemble`. Every book cash line moves the trial balance's cash, and equity absorbs the difference
(month_assembly.py), so the trial balance still sums to zero whatever is planted.

It deliberately holds no committed month (demo_months.py) and no rule about who may read a month (demo_data.py). It
builds through `month_assembly.assemble`, so its trial balance balances and its cash ties by construction.
"""

from __future__ import annotations

import calendar
import datetime as dt
import hashlib
import random
from typing import NamedTuple

from .books import Books, ExpenseLine, Invoice, PrepaidItem
from .month_assembly import Row, assemble, lines

FIRST_PERIOD, LAST_PERIOD = "2025-01", "2027-12"
ITEMS = (
    "amount_difference",
    "bank_fee",
    "deposit_in_transit",
    "outstanding_check",
    "prepaid_annual",
    "unposted_invoice",
)
_SERVICE_FEES = (2_500, 3_000, 3_500)  # booked every month; never equal to a planted fee, so amounts never cross-match
_PLANTED_FEES = (1_500, 2_000, 4_000, 4_500)


def seed_for(org: str, entity: str, period: str) -> str:
    return hashlib.sha256(f"{org}:{entity}:{period}".encode()).hexdigest()[:16]


def in_range(period: str) -> bool:
    return FIRST_PERIOD <= period <= LAST_PERIOD  # YYYY-MM strings sort as months; the caller checked the pattern


def generate_books(entity: str, period: str, org: str = "acme") -> Books:
    return _month(org, entity, period)[0]


def planted_items(entity: str, period: str, org: str = "acme") -> list[str]:
    """The items planted in the month, sorted; empty for a clean month."""
    return _month(org, entity, period)[1]


class _Base(NamedTuple):
    """The balanced month before any planted item: bank and book rows, payables, expense detail and the two months'
    activity. Planted items add to it."""

    book: list[Row]
    bank: list[Row]
    payables: list[Invoice]
    detail: list[ExpenseLine]
    activity: dict[str, int]
    prior: dict[str, int]


def _base_month(rng: random.Random, year: int, month: int) -> _Base:
    """Draws, in order, the figures every month shares. Its draws come before every planted item's, so moving them
    here changes no output (the same seed gives the same books)."""
    last = calendar.monthrange(year, month)[1]
    mm = f"{month:02d}"

    def day(d: int) -> dt.date:
        return dt.date(year, month, d)

    revenue = rng.randrange(2_500_000, 3_500_001, 1_000)
    software = rng.randrange(400_000, 600_001, 1_000)
    professional = rng.randrange(100_000, 200_001, 1_000)
    fee = rng.choice(_SERVICE_FEES)
    domains = rng.randrange(5_000, 20_001, 500)
    receipts = (rng.randrange(800_000, 1_500_001, 1_000), rng.randrange(800_000, 1_500_001, 1_000))
    vendor = rng.randrange(300_000, 1_200_001, 1_000)
    activity = {"4000": -revenue, "6000": 400_000, "6100": software, "6200": professional, "6900": fee}
    # Last month moved less than $1,000.00 on every account, so no variance is flagged unless an item makes one.
    prior = {a: v + rng.randrange(-90_000, 90_001, 1_000) for a, v in activity.items() if a != "6900"}
    prior["6900"] = rng.choice(_SERVICE_FEES)

    book: list[Row] = [
        (2, receipts[0], f"DEP-{mm}1", "Customer payments"),
        (5, domains - software, f"ACH-{mm}1", "Cloudhost hosting"),
        (10, -400_000, f"ACH-{mm}2", "Office rent"),
        (18, receipts[1], f"DEP-{mm}2", "Customer payments"),
        (22, -vendor, f"CHK-{mm}1", "Baker Supply"),
        (last, -fee, None, "Monthly service fee"),
    ]
    bank: list[Row] = [
        (2, receipts[0], f"DEP-{mm}1", "Deposit"),
        (6, domains - software, f"ACH-{mm}1", "ACH Cloudhost"),
        (10, -400_000, f"ACH-{mm}2", "ACH rent"),
        (19, receipts[1], f"DEP-{mm}2", "Deposit"),
        (25, -vendor, f"CHK-{mm}1", "Check"),
        (last, -fee, None, "Monthly service fee"),
    ]
    payables = [
        Invoice(
            number=f"INV-{mm}1",
            vendor="Baker Supply",
            date=day(6),
            amount_cents=rng.randrange(200_000, 600_001, 1_000),
            expense_account="6000",
        ),
        Invoice(number=f"INV-{mm}2", vendor="Cloudhost", date=day(15), amount_cents=software, expense_account="6100"),
    ]
    detail = [
        ExpenseLine(account="6100", date=day(5), amount_cents=software - domains, memo="Cloudhost hosting"),
        ExpenseLine(account="6100", date=day(22), amount_cents=domains, memo="Domain renewals"),
    ]
    return _Base(book, bank, payables, detail, activity, prior)


def _month(org: str, entity: str, period: str) -> tuple[Books, list[str]]:
    # One generator, one stream: reordering any random draw below changes every later generated value, and so the
    # fixtures and tests that pin them (tests/test_close_generated_months.py); add a draw at the end, never in between.
    rng = random.Random(int(seed_for(org, entity, period), 16))
    year, month = int(period[:4]), int(period[5:7])
    last = calendar.monthrange(year, month)[1]
    mm = f"{month:02d}"

    def day(d: int) -> dt.date:
        return dt.date(year, month, d)

    items = [] if rng.random() < 0.15 else sorted(rng.sample(ITEMS, rng.randint(1, 3)))
    if month == 12 and rng.random() < 0.5:
        items.append("elapsed_prepaid")

    book, bank, payables, detail, activity, prior = _base_month(rng, year, month)
    schedule: list[PrepaidItem] = []

    for item in items:  # sorted, so the draws happen in the same order for the same seed
        if item == "amount_difference":  # a transposed digit: the difference is a multiple of 9
            booked, gap = rng.randrange(100_000, 400_001, 100), rng.choice((900, 1_800, 4_500, 9_000, 18_000))
            book.append((12, -booked, f"CHK-{mm}5", "Harbor Print"))
            bank.append((15, gap - booked, f"CHK-{mm}5", "Check"))
        elif item == "bank_fee":
            bank.append((last, -rng.choice(_PLANTED_FEES), None, "Wire transfer fee"))
        elif item == "deposit_in_transit":
            book.append((last, rng.randrange(100_000, 600_001, 1_000), f"DEP-{mm}9", "Customer payments"))
        elif item == "outstanding_check":
            book.append((min(27, last), -rng.randrange(50_000, 250_001, 500), f"CHK-{mm}9", "Harbor Print"))
        elif item == "prepaid_annual":
            annual = rng.randrange(120_000, 600_001, 1_200)
            end = dt.date(year + 1, month, 1) - dt.timedelta(days=1)  # twelve months, this one included
            book.append((4, -annual, f"ACH-{mm}9", "Draftline annual design license"))
            bank.append((5, -annual, f"ACH-{mm}9", "ACH Draftline"))
            detail.append(
                ExpenseLine(
                    account="6100",
                    date=day(4),
                    amount_cents=annual,
                    memo="Draftline annual design license",
                    service_start=day(1),
                    service_end=end,
                )
            )
            activity["6100"] += annual
        elif item == "unposted_invoice":
            payables.append(
                Invoice(
                    number=f"INV-{mm}9",
                    vendor="Dunn & Co",
                    date=day(26),
                    amount_cents=rng.randrange(20_000, 300_001, 500),
                    expense_account=rng.choice(("6000", "6100", "6200")),
                    posted_to_gl=False,
                )
            )
        elif item == "elapsed_prepaid":
            schedule.append(
                PrepaidItem(
                    memo="Harbor Print service contract",
                    remaining_cents=rng.randrange(60_000, 240_001, 1_000),
                    expense_account="6200",
                    service_end=day(last),
                )
            )

    books = assemble(
        entity,
        period,
        opening_cents=rng.randrange(4_000_000, 7_000_001, 100),
        book_cash=lines(period, sorted(book, key=lambda r: r[0])),
        bank_lines=lines(period, sorted(bank, key=lambda r: r[0])),
        payables=payables,
        expense_detail=detail,
        activity=activity,
        prior_activity=prior,
        receivables_cents=rng.randrange(1_000_000, 2_000_001, 1_000),
        prepaid_schedule=schedule,
    )
    return books, items
