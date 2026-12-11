"""The committed demo months for acme-retail (`NAME` Acme Retail), July to November 2026: `CATALOGUE`, period -> the
month's builder and one plain line of what it demonstrates.

A second operating company of the demo organization, invented: three stores, card settlements a few times a month, a
store lease, a point-of-sale subscription, an outside bookkeeper and the card processor's monthly merchant fee (booked
every month, so only an extra charge is an exception). Its figures describe no real company.

Each month is built through `month_assembly.assemble`, so it balances and its cash ties by construction, except
November, whose payables subledger is edited after assembly on purpose: it is the month that blocks the close.

The months chain through the decision a careful approver makes (tests/test_close_demo_entities.py): each month's
`prior_activity` and opening cash are the month before's after the entries approved, so September's rejected duplicate
never reaches October. It deliberately holds no rule about who may read a month (demo_data.py) and no check (checks.py).
"""

from __future__ import annotations

import datetime as dt

from .books import Books, ExpenseLine
from .demo_months import Month
from .month_assembly import assemble, invoice, lines

ENTITY, NAME = "acme-retail", "Acme Retail"
LEASE = 650_000


def _activity(revenue: int, software: int, bookkeeping: int, merchant_fees: int) -> dict[str, int]:
    return {"4000": -revenue, "6000": LEASE, "6100": software, "6200": bookkeeping, "6900": merchant_fees}


def _pos(period: str, cents: int, memo: str = "Tillbox point-of-sale subscription") -> ExpenseLine:
    return ExpenseLine(
        account="6100", date=dt.date(int(period[:4]), int(period[5:7]), 9), amount_cents=cents, memo=memo
    )


def july() -> Books:
    p = "2026-07"
    return assemble(
        ENTITY,
        p,
        opening_cents=8_240_000,
        book_cash=lines(
            p,
            [
                (3, 1_450_000, "DEP-R71", "Card settlement"),
                (6, -LEASE, "ACH-R71", "Store lease"),
                (9, -90_000, "ACH-R72", "Tillbox subscription"),
                (13, 1_380_000, "DEP-R72", "Card settlement"),
                (20, -1_640_000, "CHK-1071", "Granite Wholesale"),
                (24, 1_290_000, "DEP-R73", "Card settlement"),
                (31, 640_000, "DEP-R74", "Card settlement"),
                (31, -115_000, None, "Merchant service fee"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (3, 1_450_000, "DEP-R71", "Card settlement"),
                (6, -LEASE, "ACH-R71", "ACH Elmwood Plaza"),
                (9, -90_000, "ACH-R72", "ACH Tillbox"),
                (13, 1_380_000, "DEP-R72", "Card settlement"),
                (23, -1_640_000, "CHK-1071", "Check 1071"),
                (24, 1_290_000, "DEP-R73", "Card settlement"),
                (31, -115_000, None, "Merchant service fee"),
                (31, -4_500, None, "Card terminal rental fee"),
            ],
        ),
        payables=[
            invoice(p, 1, "INV-E107", "Elmwood Plaza", LEASE, "6000"),
            invoice(p, 9, "INV-T107", "Tillbox", 90_000, "6100"),
            invoice(p, 28, "INV-4390", "Lane & Pike Bookkeeping", 180_000, "6200"),
        ],
        expense_detail=[_pos(p, 90_000)],
        activity=_activity(4_700_000, 90_000, 180_000, 115_000),
        prior_activity=_activity(4_650_000, 90_000, 175_000, 113_000),
        receivables_cents=2_100_000,
    )


def august() -> Books:
    p = "2026-08"
    return assemble(
        ENTITY,
        p,
        opening_cents=10_500_500,
        book_cash=lines(
            p,
            [
                (4, 1_510_000, "DEP-R81", "Card settlement"),
                (6, -LEASE, "ACH-R81", "Store lease"),
                (9, -90_000, "ACH-R82", "Tillbox subscription"),
                (14, 1_420_000, "DEP-R82", "Card settlement"),
                (21, -2_050_000, "CHK-1081", "Granite Wholesale"),
                (27, 1_350_000, "DEP-R83", "Card settlement"),
                (31, -117_000, None, "Merchant service fee"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (4, 1_510_000, "DEP-R81", "Card settlement"),
                (6, -LEASE, "ACH-R81", "ACH Elmwood Plaza"),
                (10, -90_000, "ACH-R82", "ACH Tillbox"),
                (14, 1_420_000, "DEP-R82", "Card settlement"),
                (19, 212_000, None, "ACH credit"),
                (25, -2_050_000, "CHK-1081", "Check 1081"),
                (27, 1_350_000, "DEP-R83", "Card settlement"),
                (31, -117_000, None, "Merchant service fee"),
            ],
        ),
        payables=[
            invoice(p, 1, "INV-E108", "Elmwood Plaza", LEASE, "6000"),
            invoice(p, 9, "INV-T108", "Tillbox", 90_000, "6100"),
            invoice(p, 29, "INV-LP-4410", "Lane & Pike Bookkeeping", 35_000, "6200", posted=False),
        ],
        expense_detail=[_pos(p, 90_000)],
        activity=_activity(4_820_000, 90_000, 150_000, 117_000),
        prior_activity=_activity(4_700_000, 90_000, 180_000, 119_500),
        receivables_cents=2_150_000,
    )


def september() -> Books:
    p = "2026-09"
    return assemble(
        ENTITY,
        p,
        opening_cents=11_873_500,
        book_cash=lines(
            p,
            [
                (2, 1_480_000, "DEP-R91", "Card settlement"),
                (8, -LEASE, "ACH-R91", "Store lease"),
                (9, -90_000, "ACH-R92", "Tillbox subscription"),
                (15, 1_390_000, "DEP-R92", "Card settlement"),
                (21, -1_880_000, "CHK-1091", "Granite Wholesale"),
                (28, 1_310_000, "DEP-R93", "Card settlement"),
                (30, -116_000, None, "Merchant service fee"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (2, 1_480_000, "DEP-R91", "Card settlement"),
                (8, -LEASE, "ACH-R91", "ACH Elmwood Plaza"),
                (9, -90_000, "ACH-R92", "ACH Tillbox"),
                (15, 1_390_000, "DEP-R92", "Card settlement"),
                (22, -2_500, None, "Chargeback fee"),
                (24, -1_880_000, "CHK-1091", "Check 1091"),
                (28, 1_310_000, "DEP-R93", "Card settlement"),
                (30, -116_000, None, "Merchant service fee"),
            ],
        ),
        payables=[
            invoice(p, 1, "INV-E109", "Elmwood Plaza", LEASE, "6000"),
            invoice(p, 9, "INV-T109", "Tillbox", 90_000, "6100"),
            invoice(p, 9, "INV-4471", "Lane & Pike Bookkeeping", 185_000, "6200"),
            # the same bill, emailed again and keyed after the cutoff without the hyphen
            invoice(p, 28, "INV4471", "Lane & Pike Bookkeeping", 185_000, "6200", posted=False),
        ],
        expense_detail=[_pos(p, 90_000)],
        activity=_activity(4_760_000, 90_000, 185_000, 116_000),
        prior_activity=_activity(4_820_000, 90_000, 185_000, 117_000),
        receivables_cents=2_120_000,
    )


def october() -> Books:
    p = "2026-10"
    annual = _pos(p, 1_080_000, "Tillbox point-of-sale subscription, October 2026 to September 2027").model_copy(
        update={
            "date": dt.date(2026, 10, 7),
            "service_start": dt.date(2026, 10, 1),
            "service_end": dt.date(2027, 9, 30),
        }
    )
    return assemble(
        ENTITY,
        p,
        opening_cents=13_315_000,
        book_cash=lines(
            p,
            [
                (1, 1_500_000, "DEP-R101", "Card settlement"),
                (6, -LEASE, "ACH-R101", "Store lease"),
                (7, -1_080_000, "ACH-R102", "Tillbox annual subscription"),
                (14, 1_440_000, "DEP-R102", "Card settlement"),
                (20, -1_720_000, "CHK-1101", "Granite Wholesale"),
                (27, 1_370_000, "DEP-R103", "Card settlement"),
                (29, -48_000, "CHK-1102", "Signwright"),
                (31, -119_000, None, "Merchant service fee"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (1, 1_500_000, "DEP-R101", "Card settlement"),
                (6, -LEASE, "ACH-R101", "ACH Elmwood Plaza"),
                (8, -1_080_000, "ACH-R102", "ACH Tillbox"),
                (14, 1_440_000, "DEP-R102", "Card settlement"),
                (23, -1_720_000, "CHK-1101", "Check 1101"),
                (27, 1_370_000, "DEP-R103", "Card settlement"),
                (31, -119_000, None, "Merchant service fee"),
            ],
        ),
        payables=[
            invoice(p, 1, "INV-E110", "Elmwood Plaza", LEASE, "6000"),
            invoice(p, 28, "INV-4498", "Lane & Pike Bookkeeping", 180_000, "6200"),
        ],
        expense_detail=[annual],
        activity=_activity(4_850_000, 1_080_000, 180_000, 119_000),
        prior_activity=_activity(4_760_000, 90_000, 185_000, 118_500),
        receivables_cents=2_200_000,
    )


def november() -> Books:
    p = "2026-11"
    books = assemble(
        ENTITY,
        p,
        opening_cents=14_008_000,
        book_cash=lines(
            p,
            [
                (3, 1_530_000, "DEP-R111", "Card settlement"),
                (6, -LEASE, "ACH-R111", "Store lease"),
                (13, 1_460_000, "DEP-R112", "Card settlement"),
                (19, -1_900_000, "CHK-1111", "Granite Wholesale"),
                (26, 1_400_000, "DEP-R113", "Card settlement"),
                (30, -121_000, None, "Merchant service fee"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (3, 1_530_000, "DEP-R111", "Card settlement"),
                (6, -LEASE, "ACH-R111", "ACH Elmwood Plaza"),
                (13, 1_460_000, "DEP-R112", "Card settlement"),
                (23, -1_900_000, "CHK-1111", "Check 1111"),
                (26, 1_400_000, "DEP-R113", "Card settlement"),
                (30, -121_000, None, "Merchant service fee"),
            ],
        ),
        payables=[
            invoice(p, 1, "INV-E111", "Elmwood Plaza", LEASE, "6000"),
            invoice(p, 24, "INV-4520", "Lane & Pike Bookkeeping", 175_000, "6200"),
        ],
        expense_detail=[_pos(p, 90_000, "Tillbox point-of-sale subscription, November share")],
        activity=_activity(4_900_000, 90_000, 175_000, 121_000),
        prior_activity=_activity(4_850_000, 90_000, 180_000, 119_000),
        receivables_cents=2_230_000,
    )
    # The blocker: INV-4520 was edited in payables to $1,875.00 after the ledger posted it at $1,750.00, so the
    # subledger no longer ties to the payables account and no unposted invoice explains the $125.00.
    edited = [i.model_copy(update={"amount_cents": 187_500}) if i.number == "INV-4520" else i for i in books.payables]
    return books.model_copy(update={"payables": edited})


CATALOGUE: dict[str, Month] = {
    "2026-07": Month(july, "A $45.00 card-terminal fee the bank took, and Friday's card settlement still in transit."),
    "2026-08": Month(
        august, "A $350.00 bookkeeping bill missing from the ledger, and a $2,120.00 ACH credit nobody can name."
    ),
    "2026-09": Month(
        september,
        "Lane & Pike's INV-4471 ($1,850.00) was keyed again as INV4471; a careful approver rejects the copy and books "
        "only the $25.00 chargeback fee, so the month stays open.",
    ),
    "2026-10": Month(
        october, "The point-of-sale vendor billed a year at once: eleven of twelve months go to prepaid; a check open."
    ),
    "2026-11": Month(
        november,
        "Blocks the close: payables hold $125.00 more than the ledger for INV-4520 and nothing explains it.",
    ),
}
