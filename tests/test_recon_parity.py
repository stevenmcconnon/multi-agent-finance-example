"""The Rust reconciliation (services/recon-rs) must give the Python reference's answer for every input.

Python stays the reference; this test is what lets the Rust port exist beside it. Skipped until `make recon`
has built the binary (continuous integration builds it first, so there it always runs)."""

from __future__ import annotations

import json
import random
import subprocess
from datetime import date, timedelta

import pytest
from finance_agents.close.books import CashLine, demo_books
from finance_agents.close.checks import reconcile_bank
from finance_agents.close.recon_engine import recon_bin

BIN = recon_bin()
pytestmark = pytest.mark.skipif(not BIN.exists(), reason="recon binary not built (make recon)")


def _rust(book_opening: int, book: list[CashLine], bank_opening: int, bank: list[CashLine]) -> dict:
    payload = {
        "book_opening_cents": book_opening,
        "bank_opening_cents": bank_opening,
        "book": [line.model_dump(mode="json") for line in book],
        "bank": [line.model_dump(mode="json") for line in bank],
    }
    done = subprocess.run([str(BIN)], input=json.dumps(payload), capture_output=True, text=True, timeout=10)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _lines(rng: random.Random, count: int) -> list[CashLine]:
    """Deliberately collision-heavy: few amounts, few references, a short date range."""
    return [
        CashLine(
            date=date(2026, 11, 1) + timedelta(days=rng.randrange(40)),
            amount_cents=rng.choice([-120_000, -3_500, 0, 3_500, 450_000, rng.randrange(-(10**7), 10**7)]),
            ref=rng.choice([None, "", "CHK-1", "CHK-2", "DEP-1", f"R{rng.randrange(6)}"]),
            memo=rng.choice(["", "Monthly service fee", "Dépôt"]),
        )
        for _ in range(count)
    ]


def test_demo_month_matches_the_reference():
    b = demo_books()
    expected = reconcile_bank(b.book_opening_cents, b.book_cash, b.bank_opening_cents, b.bank_lines)
    assert _rust(b.book_opening_cents, b.book_cash, b.bank_opening_cents, b.bank_lines) == expected.model_dump(
        mode="json"
    )


def test_random_months_match_the_reference():
    rng = random.Random(20261130)  # seeded: a failure reproduces
    for case in range(200):
        book, bank = _lines(rng, rng.randrange(10)), _lines(rng, rng.randrange(10))
        opening = rng.randrange(-(10**8), 10**8)
        expected = reconcile_bank(opening, book, opening + 1, bank).model_dump(mode="json")
        assert _rust(opening, book, opening + 1, bank) == expected, f"case {case}"


def test_bad_input_is_refused_not_guessed():
    done = subprocess.run([str(BIN)], input="{}", capture_output=True, text=True, timeout=10)
    assert done.returncode == 2 and done.stdout == "" and done.stderr.strip()
