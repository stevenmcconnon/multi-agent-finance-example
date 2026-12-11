"""The committed demo months for acme-us (`NAME` Acme US), May to December 2026: `CATALOGUE`, period -> the month's
builder and one plain line of what it demonstrates. `Month` is shared with the other entities' catalogues
(demo_retail.py, demo_labs.py).

Each month but the pinned November is built through `month_assembly.assemble`, so it balances and its cash ties by
construction. It deliberately holds no generated month (generated_months.py), no rule about who may read a month
(demo_data.py) and no check (checks.py).

The months chain: each month's `prior_activity` is the month before's activity after its entries post, and its opening
cash is the month before's ledger cash after them (tests/test_close_demo_months.py runs the chain through the graph).
November is `books.demo_books()`, unchanged; the months around it were written to meet it. Because the books carry no
reconciling item from the month before (month_assembly.py), September's uncleared check and October's short deposit
never reach the next bank statement.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import NamedTuple

from . import books as bk
from .books import Books, ExpenseLine, PrepaidItem
from .month_assembly import assemble, invoice, lines

ENTITY, NAME = "acme-us", "Acme US"


def _activity(revenue: int, software: int, professional: int, fees: int) -> dict[str, int]:
    return {"4000": -revenue, "6000": 400_000, "6100": software, "6200": professional, "6900": fees}


def _software(period: str, hosting: int, other: tuple[int, str] = (10_000, "Domain renewals")) -> list[ExpenseLine]:
    """The month's software expense lines: hosting, and one smaller line."""
    year, month = int(period[:4]), int(period[5:7])
    return [
        ExpenseLine(account="6100", date=dt.date(year, month, 5), amount_cents=hosting, memo="Cloudhost hosting"),
        ExpenseLine(account="6100", date=dt.date(year, month, 22), amount_cents=other[0], memo=other[1]),
    ]


def may() -> Books:
    p = "2026-05"
    return assemble(
        ENTITY,
        p,
        opening_cents=3_600_000,
        book_cash=lines(
            p,
            [
                (4, 1_050_000, "DEP-051", "Customer payments"),
                (6, -420_000, "ACH-151", "Cloudhost hosting"),
                (11, -400_000, "ACH-152", "Office rent"),
                (19, 880_000, "DEP-052", "Customer payments"),
                (26, -1_150_000, "CHK-251", "Baker Supply"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (4, 1_050_000, "DEP-051", "Deposit"),
                (7, -420_000, "ACH-151", "ACH Cloudhost"),
                (11, -400_000, "ACH-152", "ACH rent"),
                (20, 880_000, "DEP-052", "Deposit"),
                (28, -1_150_000, "CHK-251", "Check 251"),
                (29, 125_000, None, "Incoming wire"),
                (29, -3_000, None, "Incoming wire fee"),
            ],
        ),
        payables=[
            invoice(p, 8, "INV-810", "Baker Supply", 280_000, "6000"),
            invoice(p, 15, "INV-815", "Cloudhost", 430_000, "6100"),
        ],
        expense_detail=_software(p, 420_000),
        activity=_activity(2_550_000, 430_000, 120_000, 0),
        prior_activity=_activity(2_500_000, 425_000, 115_000, 0),
        receivables_cents=1_300_000,
    )


def june() -> Books:
    p = "2026-06"
    return assemble(
        ENTITY,
        p,
        opening_cents=3_557_000,
        book_cash=lines(
            p,
            [
                (2, 1_150_000, "DEP-061", "Customer payments"),
                (5, -410_000, "ACH-161", "Cloudhost hosting"),
                (10, -400_000, "ACH-162", "Office rent"),
                (17, 760_000, "DEP-062", "Customer payments"),
                (23, -1_112_000, "CHK-261", "Baker Supply"),
                (30, 410_000, "DEP-063", "Customer payments"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (2, 1_150_000, "DEP-061", "Deposit"),
                (6, -410_000, "ACH-161", "ACH Cloudhost"),
                (10, -400_000, "ACH-162", "ACH rent"),
                (18, 760_000, "DEP-062", "Deposit"),
                (26, -1_112_000, "CHK-261", "Check 261"),
            ],
        ),
        payables=[
            invoice(p, 9, "INV-820", "Baker Supply", 300_000, "6000"),
            invoice(p, 15, "INV-825", "Cloudhost", 420_000, "6100"),
            invoice(p, 29, "INV-827", "Cloudhost", 15_000, "6100", posted=False),
        ],
        expense_detail=_software(p, 410_000),
        activity=_activity(2_600_000, 420_000, 120_000, 0),
        prior_activity=_activity(2_550_000, 430_000, 120_000, 3_000),
        receivables_cents=1_350_000,
    )


def july() -> Books:
    p = "2026-07"
    annual = ExpenseLine(
        account="6100",
        date=dt.date(2026, 7, 8),
        amount_cents=240_000,
        memo="Annual reporting software license",
        service_start=dt.date(2026, 7, 1),
        service_end=dt.date(2027, 6, 30),
    )
    return assemble(
        ENTITY,
        p,
        opening_cents=3_955_000,
        book_cash=lines(
            p,
            [
                (1, 1_150_000, "DEP-071", "Customer payments"),
                (6, -410_000, "ACH-171", "Cloudhost hosting"),
                (8, -240_000, "ACH-173", "Annual reporting software license"),
                (10, -400_000, "ACH-172", "Office rent"),
                (16, 980_000, "DEP-072", "Customer payments"),
                (24, -1_122_500, "CHK-271", "Baker Supply"),
                (28, 350_000, "DEP-073", "Customer payments"),
                (29, -60_000, "CHK-272", "Harbor Print"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (1, 1_150_000, "DEP-071", "Deposit"),
                (7, -410_000, "ACH-171", "ACH Cloudhost"),
                (9, -240_000, "ACH-173", "ACH license"),
                (10, -400_000, "ACH-172", "ACH rent"),
                (17, 980_000, "DEP-072", "Deposit"),
                (28, -1_122_500, "CHK-271", "Check 271"),
                (29, 350_000, "DEP-073", "Deposit"),
            ],
        ),
        payables=[
            invoice(p, 7, "INV-830", "Baker Supply", 350_000, "6000"),
            invoice(p, 15, "INV-835", "Cloudhost", 420_000, "6100"),
        ],
        expense_detail=[*_software(p, 410_000), annual],
        activity=_activity(2_650_000, 660_000, 125_000, 0),
        prior_activity=_activity(2_600_000, 435_000, 120_000, 0),
        receivables_cents=1_380_000,
    )


def august() -> Books:
    p = "2026-08"
    return assemble(
        ENTITY,
        p,
        opening_cents=4_202_500,
        book_cash=lines(
            p,
            [
                (3, 1_100_000, "DEP-081", "Customer payments"),
                (5, -440_000, "ACH-181", "Cloudhost hosting"),
                (10, -400_000, "ACH-182", "Office rent"),
                (14, -125_000, "CHK-281", "Dunn & Co"),
                (20, 900_000, "DEP-082", "Customer payments"),
                (25, 650_000, "DEP-083", "Customer payments"),
                (27, -1_400_000, "CHK-282", "Baker Supply"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (3, 1_100_000, "DEP-081", "Deposit"),
                (6, -440_000, "ACH-181", "ACH Cloudhost"),
                (10, -400_000, "ACH-182", "ACH rent"),
                (18, -125_000, "CHK-281", "Check 281"),
                (21, 900_000, "DEP-082", "Deposit"),
                (26, 650_000, "DEP-083", "Deposit"),
                (31, -1_400_000, "CHK-282", "Check 282"),
            ],
        ),
        payables=[
            invoice(p, 7, "INV-840", "Baker Supply", 300_000, "6000"),
            invoice(p, 15, "INV-845", "Cloudhost", 450_000, "6100"),
        ],
        expense_detail=_software(p, 440_000),
        activity=_activity(2_700_000, 450_000, 130_000, 0),
        prior_activity=_activity(2_650_000, 440_000, 125_000, 0),
        receivables_cents=1_400_000,
    )


def september() -> Books:
    p = "2026-09"
    return assemble(
        ENTITY,
        p,
        opening_cents=4_487_500,
        book_cash=lines(
            p,
            [
                (2, 1_250_000, "DEP-091", "Customer payments"),
                (4, -460_000, "ACH-191", "Cloudhost hosting"),
                (10, -400_000, "ACH-192", "Office rent"),
                (18, 950_000, "DEP-092", "Customer payments"),
                (22, -1_000_000, "ACH-193", "Baker Supply"),
                (28, -85_000, "CHK-291", "Harbor Print"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (2, 1_250_000, "DEP-091", "Deposit"),
                (5, -460_000, "ACH-191", "ACH Cloudhost"),
                (10, -400_000, "ACH-192", "ACH rent"),
                (19, 950_000, "DEP-092", "Deposit"),
                (22, -1_000_000, "ACH-193", "ACH Baker Supply"),
                (30, -2_500, None, "Monthly service fee"),
            ],
        ),
        payables=[
            invoice(p, 15, "INV-852", "Cloudhost", 470_000, "6100"),
            invoice(p, 24, "INV-855", "Dunn & Co", 135_000, "6200"),
        ],
        expense_detail=_software(p, 460_000),
        activity=_activity(2_800_000, 470_000, 135_000, 0),
        prior_activity=_activity(2_700_000, 450_000, 130_000, 0),
        receivables_cents=1_350_000,
    )


def october() -> Books:
    p = "2026-10"
    return assemble(
        ENTITY,
        p,
        opening_cents=4_740_000,
        book_cash=lines(
            p,
            [
                (2, 1_300_000, "DEP-094", "Customer payments"),
                (6, -490_000, "ACH-194", "Cloudhost hosting"),
                (10, -400_000, "ACH-195", "Office rent"),
                (15, 320_000, "DEP-095", "Lane Co payment"),
                (20, -1_350_000, "CHK-294", "Baker Supply"),
                (22, 880_000, "DEP-096", "Customer payments"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (2, 1_300_000, "DEP-094", "Deposit"),
                (7, -490_000, "ACH-194", "ACH Cloudhost"),
                (10, -400_000, "ACH-195", "ACH rent"),
                (16, 315_000, "DEP-095", "Deposit"),
                (23, -1_350_000, "CHK-294", "Check 294"),
                (23, 880_000, "DEP-096", "Deposit"),
            ],
        ),
        payables=[
            invoice(p, 15, "INV-862", "Cloudhost", 500_000, "6100"),
            invoice(p, 29, "INV-866", "Dunn & Co", 60_000, "6200", posted=False),
        ],
        expense_detail=_software(p, 490_000),
        activity=_activity(2_850_000, 500_000, 80_000, 0),
        prior_activity=_activity(2_800_000, 470_000, 135_000, 2_500),
        receivables_cents=1_450_000,
    )


def december() -> Books:
    p = "2026-12"
    return assemble(
        ENTITY,
        p,
        opening_cents=6_413_500,
        book_cash=lines(
            p,
            [
                (1, 1_400_000, "DEP-121", "Customer payments"),
                (4, -480_000, "ACH-221", "Cloudhost hosting"),
                (10, -400_000, "ACH-222", "Office rent"),
                (15, -950_000, "CHK-321", "Baker Supply"),
                (19, 700_000, "DEP-122", "Customer payments"),
                (31, 520_000, "DEP-123", "Customer payments"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (1, 1_400_000, "DEP-121", "Deposit"),
                (5, -480_000, "ACH-221", "ACH Cloudhost"),
                (10, -400_000, "ACH-222", "ACH rent"),
                (18, -950_000, "CHK-321", "Check 321"),
                (21, 700_000, "DEP-122", "Deposit"),
                (31, -3_500, None, "Monthly service fee"),
            ],
        ),
        payables=[
            invoice(p, 8, "INV-891", "Baker Supply", 400_000, "6000"),
            invoice(p, 20, "INV-895", "Dunn & Co", 300_000, "6200"),
        ],
        expense_detail=_software(p, 480_000, (30_000, "Draftline license, December share")),
        activity=_activity(3_100_000, 510_000, 300_000, 0),
        prior_activity=_activity(3_000_000, 480_000, 390_000, 3_500),
        receivables_cents=1_600_000,
        prepaid_schedule=[
            PrepaidItem(
                memo="Draftline annual design license",
                remaining_cents=300_000,
                expense_account="6100",
                service_end=dt.date(2027, 10, 31),
            ),
            PrepaidItem(
                memo="Harbor Print service contract",
                remaining_cents=120_000,
                expense_account="6200",
                service_end=dt.date(2026, 12, 31),
            ),
        ],
    )


class Month(NamedTuple):
    build: Callable[[], Books]
    note: str  # what the month demonstrates, in one plain line


CATALOGUE: dict[str, Month] = {
    "2026-05": Month(may, "A $30.00 wire fee to book, and a $1,250.00 incoming wire nobody can name goes to a person."),
    "2026-06": Month(june, "A $150.00 hosting invoice missing from the ledger, and a deposit still in transit."),
    "2026-07": Month(
        july, "A year of reporting software paid and expensed in July: eleven months go to prepaid; a check uncleared."
    ),
    "2026-08": Month(august, "A clean month: everything reconciles, nothing to post; the controller confirms."),
    "2026-09": Month(september, "A $25.00 bank fee to book and a check not yet cleared: one entry, one timing item."),
    "2026-10": Month(
        october, "An invoice missing from the ledger, and a deposit the bank credited $50.00 short for a person."
    ),
    "2026-11": Month(
        bk.demo_books, "Six planted exceptions: three entries, two timing items and a transposed check for a person."
    ),
    "2026-12": Month(
        december, "Fiscal year-end: a bank fee and an ended prepaid post first, then a second run closes the year."
    ),
}
