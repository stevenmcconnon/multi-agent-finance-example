"""Books generated on demand (close/generated_months.py): the same invariants as the committed months for any request,
the same books for the same request in any process, and a sample run through the real graph offline."""

from __future__ import annotations

import os
import random
import subprocess
import sys
import uuid

import pytest
from finance_agents.close import books as bk
from finance_agents.close import checks, demo_months, generated_months, service, wiring
from finance_agents.close.demo_data import demo_source
from finance_agents.close.ledger import MemoryLedger
from test_close_demo_months import ALICE, CAROL, GLOBEX, invariants, wire

RANGE = [f"{y}-{m:02d}" for y in (2025, 2026, 2027) for m in range(1, 13)]
GENERATED = [p for p in RANGE if p not in demo_months.CATALOGUE]
ENTITIES = ["acme-us", "acme-uk", "acme-de", "acme-fr", "acme-jp", "acme-ca"]
PAIRS = [(e, p) for e in ENTITIES for p in RANGE]  # 216 (entity, period) pairs
INCOME_STATEMENT = ("4000", "6000", "6100", "6200", "6900")
ENTRY_KIND = {  # planted item -> the kind of the entry it calls for
    "bank_fee": "bank_fee",
    "unposted_invoice": "unposted_invoice",
    "prepaid_annual": "prepaid_reclass",
    "elapsed_prepaid": "elapsed_prepaid",
}


@pytest.fixture(autouse=True)
def reset_graph():
    yield
    wiring.configure()


def test_the_range_is_stated_and_holds_the_catalogue():
    assert (generated_months.FIRST_PERIOD, generated_months.LAST_PERIOD) == ("2025-01", "2027-12")
    assert len(PAIRS) >= 200 and set(demo_months.CATALOGUE) <= set(RANGE)


@pytest.mark.parametrize("entity,period", PAIRS)
def test_any_generated_month_holds_the_invariants_and_is_deterministic(entity, period):
    b = generated_months.generate_books(entity, period)
    assert (b.entity, b.period) == (entity, period)
    invariants(b)
    assert b == generated_months.generate_books(entity, period)
    rec = checks.reconcile_bank(b.book_opening_cents, b.book_cash, b.bank_opening_cents, b.bank_lines)
    # Every line only the bank has is a fee the checks book; nothing is left that no check can name.
    assert all(x.amount_cents < 0 and "fee" in x.memo.lower() for x in rec.bank_only)
    # Each income and expense balance is non-zero after the month's entries, so a year-end closing entry names every
    # account an earlier month of the year posted to (the ledgers' order rule, close/ledger.py).
    assert all(b.trial_balance[a] for a in INCOME_STATEMENT)
    assert checks.is_year_end(b) == period.endswith("-12")
    assert (bk.RETAINED_EARNINGS in b.chart) == period.endswith("-12")
    assert set(generated_months.planted_items(entity, period)) <= {*generated_months.ITEMS, "elapsed_prepaid"}


def test_the_seed_comes_from_the_organization_the_entity_and_the_period():
    seeds = {generated_months.seed_for(o, e, p) for o in ("acme", "globex") for e, p in PAIRS[:40]}
    assert len(seeds) == 80
    assert generated_months.seed_for("acme", "acme-us", "2025-03") == generated_months.seed_for(
        "acme", "acme-us", "2025-03"
    )


def test_the_same_request_gives_the_same_books_in_another_process():
    """hashlib, not Python's salted `hash`: a child process with a different hash seed builds the same bytes."""
    code = (
        "from finance_agents.close.generated_months import generate_books as g; "
        "print(g('acme-us', '2025-03').model_dump_json() + g('acme-us', '2027-12').model_dump_json())"
    )
    child = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONHASHSEED": "12345"},
    )
    here = generated_months.generate_books("acme-us", "2025-03").model_dump_json()
    assert child.stdout.strip() == here + generated_months.generate_books("acme-us", "2027-12").model_dump_json()


def test_the_generator_makes_every_kind_of_month_across_the_range():
    seen = [tuple(generated_months.planted_items(e, p)) for e, p in PAIRS]
    assert () in seen  # a clean month: nothing at all
    assert {i for items in seen for i in items} == {*generated_months.ITEMS, "elapsed_prepaid"}
    assert all("elapsed_prepaid" not in items or p.endswith("-12") for items, (_, p) in zip(seen, PAIRS, strict=True))


def test_demo_source_serves_generated_months_in_range_to_acme_us_only():
    assert demo_source(ALICE, "acme-us", "2025-03") == generated_months.generate_books("acme-us", "2025-03")
    assert demo_source(ALICE, "acme-us", "2026-11") == bk.demo_books()  # the catalogue wins inside the range
    for who, entity, period in (
        (ALICE, "acme-us", "2024-12"),
        (ALICE, "acme-us", "2028-01"),
        (ALICE, "acme-uk", "2025-03"),
        (GLOBEX, "acme-us", "2025-03"),
    ):
        with pytest.raises(KeyError):
            demo_source(who, entity, period)


def _sample() -> list[str]:
    """24 generated periods, Decembers included, in a fixed shuffled order (out of order on purpose)."""
    rng = random.Random(2026)
    decembers = [p for p in GENERATED if p.endswith("-12")]
    rest = rng.sample([p for p in GENERATED if not p.endswith("-12")], 24 - len(decembers))
    sample = decembers + rest
    rng.shuffle(sample)
    return sample


async def test_a_sample_of_generated_months_closes_end_to_end_in_one_ledger():
    """One ledger for all 24, closed out of order. A generated month plants no blocker, so each must close: after one
    approval, or at a year-end with adjusting entries after a second run for the closing entry. The package holds
    exactly the entries, timing items and items for a person that the planted items call for."""
    wire(MemoryLedger())
    for period in _sample():
        items = generated_months.planted_items("acme-us", period)
        for run in range(2):
            started = await service.start_close(ALICE, "acme-us", period, f"g-{uuid.uuid4().hex}")
            assert started["status"] == "awaiting_approval", (period, started.get("report", {}).get("reason"))
            package = started["package"]
            adjusting = {ENTRY_KIND[i] for i in items if i in ENTRY_KIND}
            # a year-end proposes its closing entry once nothing is left to adjust: in run 1 if nothing was, else run 2
            want = adjusting if run == 0 and adjusting else {"year_end_closing"} if period.endswith("-12") else set()
            assert {e["source"].split(":")[0] for e in package["entries"]} == want, (period, items, run)
            timing = {"outstanding_check", "deposit_in_transit"} & set(items)
            assert {f["kind"] for f in package["timing"]} == timing, (period, items)
            assert [f["kind"] for f in package["needs_a_person"]] == (
                ["amount_mismatch"] if "amount_difference" in items else []
            )
            assert package["review"]["trial_balance_sums_to_zero"]
            done = await service.decide(CAROL, started["thread_id"], [e["id"] for e in package["entries"]])
            source = done["report"]["books_source"]
            assert source["kind"] == "generated"
            assert source["seed"] == generated_months.seed_for("acme", "acme-us", period)
            if done["status"] == "closed":
                break
            assert period.endswith("-12") and "year_end_closing_required" in done["report"]["reason"], (period, done)
        assert done["status"] == "closed", (period, done["report"]["reason"])
