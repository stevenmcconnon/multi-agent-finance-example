"""The committed demo months for acme-labs (`NAME` Acme Labs), September to December 2026: `CATALOGUE`, period -> the
month's builder and one plain line of what it demonstrates.

A small research subsidiary of the demo organization, invented: it bills its parent (Acme US) for research services,
rents lab space, licenses simulation software and pays contract researchers, so it runs at a loss, and its December
year-end closes a loss to retained earnings in one run (nothing is left to adjust). Its figures describe no real
company.

Each month is built through `month_assembly.assemble`, so it balances and its cash ties by construction. The months
chain through the decision a careful approver makes (tests/test_close_demo_entities.py): October's invoice billed to
the parent is rejected and never reaches November. Every income and expense account a month before December posts to
still carries a December balance, so the closing entry names it (close/ledger.py's order rule). It deliberately holds no
rule about who may read a month (demo_data.py) and no check (checks.py).
"""

from __future__ import annotations

from .books import Books
from .demo_months import Month
from .month_assembly import assemble, invoice, lines

ENTITY, NAME = "acme-labs", "Acme Labs"
RENT, FEE = 180_000, 1_500  # lab rent and the bank's account maintenance fee, booked every month


def _activity(revenue: int, software: int, researchers: int, fees: int = FEE) -> dict[str, int]:
    return {"4000": -revenue, "6000": RENT, "6100": software, "6200": researchers, "6900": fees}


def september() -> Books:
    p = "2026-09"
    return assemble(
        ENTITY,
        p,
        opening_cents=1_250_000,
        book_cash=lines(
            p,
            [
                (1, 300_000, "DEP-L91", "Acme US research services"),
                (4, -RENT, "ACH-L91", "Lab rent"),
                (8, -60_000, "ACH-L92", "Simulation licences"),
                (15, -140_000, "CHK-591", "Contract researchers"),
                (30, -FEE, None, "Account maintenance fee"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (1, 300_000, "DEP-L91", "Incoming wire Acme US"),
                (2, -2_000, None, "Incoming wire fee"),
                (4, -RENT, "ACH-L91", "ACH lab rent"),
                (8, -60_000, "ACH-L92", "ACH Gridcalc"),
                (17, -140_000, "CHK-591", "Check 591"),
                (30, -FEE, None, "Account maintenance fee"),
            ],
        ),
        payables=[invoice(p, 25, "INV-CL-301", "Corner Lab Supply", 18_000, "6200")],
        expense_detail=[],
        activity=_activity(300_000, 60_000, 140_000),
        prior_activity=_activity(300_000, 58_000, 135_000),
        receivables_cents=300_000,
    )


def october() -> Books:
    p = "2026-10"
    return assemble(
        ENTITY,
        p,
        opening_cents=1_166_500,
        book_cash=lines(
            p,
            [
                (1, 300_000, "DEP-L101", "Acme US research services"),
                (5, -RENT, "ACH-L101", "Lab rent"),
                (8, -60_000, "ACH-L102", "Simulation licences"),
                (16, -120_000, "CHK-5101", "Contract researchers"),
                (31, -FEE, None, "Account maintenance fee"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (1, 300_000, "DEP-L101", "Incoming wire Acme US"),
                (5, -RENT, "ACH-L101", "ACH lab rent"),
                (8, -60_000, "ACH-L102", "ACH Gridcalc"),
                (20, -120_000, "CHK-5101", "Check 5101"),
                (31, -FEE, None, "Account maintenance fee"),
            ],
        ),
        payables=[
            invoice(p, 21, "INV-CL-310", "Corner Lab Supply", 22_000, "6200", posted=False),
            # addressed to the parent and keyed into the subsidiary's payables by mistake
            invoice(p, 27, "QH-2290", "Quarry Hill Instruments, bill to Acme US", 640_000, "6200", posted=False),
        ],
        expense_detail=[],
        activity=_activity(300_000, 60_000, 120_000),
        prior_activity=_activity(300_000, 60_000, 140_000, 3_500),
        receivables_cents=300_000,
    )


def november() -> Books:
    p = "2026-11"
    return assemble(
        ENTITY,
        p,
        opening_cents=1_105_000,
        book_cash=lines(
            p,
            [
                (2, 320_000, "DEP-L111", "Acme US research services"),
                (4, -RENT, "ACH-L111", "Lab rent"),
                (9, -60_000, "ACH-L112", "Simulation licences"),
                (24, -145_000, "CHK-5111", "Contract researchers"),
                (30, -FEE, None, "Account maintenance fee"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (2, 320_000, "DEP-L111", "Incoming wire Acme US"),
                (4, -RENT, "ACH-L111", "ACH lab rent"),
                (9, -60_000, "ACH-L112", "ACH Gridcalc"),
                (18, 50_000, None, "Deposit"),
                (30, -FEE, None, "Account maintenance fee"),
            ],
        ),
        payables=[invoice(p, 27, "INV-GC-1104", "Gridcalc", 24_000, "6100", posted=False)],
        expense_detail=[],
        activity=_activity(320_000, 60_000, 145_000),
        prior_activity=_activity(300_000, 60_000, 142_000),
        receivables_cents=320_000,
    )


def december() -> Books:
    p = "2026-12"
    return assemble(
        ENTITY,
        p,
        opening_cents=1_038_500,
        book_cash=lines(
            p,
            [
                (1, 300_000, "DEP-L121", "Acme US research services"),
                (4, -RENT, "ACH-L121", "Lab rent"),
                (8, -60_000, "ACH-L122", "Simulation licences"),
                (15, -150_000, "CHK-5121", "Contract researchers"),
                (31, 200_000, "DEP-L122", "Acme US research services"),
                (31, -FEE, None, "Account maintenance fee"),
            ],
        ),
        bank_lines=lines(
            p,
            [
                (1, 300_000, "DEP-L121", "Incoming wire Acme US"),
                (4, -RENT, "ACH-L121", "ACH lab rent"),
                (8, -60_000, "ACH-L122", "ACH Gridcalc"),
                (18, -150_000, "CHK-5121", "Check 5121"),
                (31, -FEE, None, "Account maintenance fee"),
            ],
        ),
        payables=[invoice(p, 10, "INV-CL-322", "Corner Lab Supply", 16_000, "6200")],
        expense_detail=[],
        activity=_activity(300_000, 60_000, 150_000),
        prior_activity=_activity(320_000, 84_000, 145_000),
        receivables_cents=120_000,
    )


CATALOGUE: dict[str, Month] = {
    "2026-09": Month(september, "A $20.00 incoming wire fee the books do not have: one entry, then the month closes."),
    "2026-10": Month(
        october,
        "Two invoices missing from the ledger; QH-2290 ($6,400.00) is billed to Acme US, not Acme Labs, so a careful "
        "approver rejects it and the month stays open.",
    ),
    "2026-11": Month(
        november, "A $240.00 licence true-up to book, a researchers' check uncleared, and a $500.00 deposit to name."
    ),
    "2026-12": Month(
        december, "Fiscal year-end with nothing to adjust: one run proposes the closing entry and books a $915.00 loss."
    ),
}
