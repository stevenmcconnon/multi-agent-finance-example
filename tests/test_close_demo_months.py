"""The committed demo months (close/demo_months.py) and who may read them (close/demo_data.py), offline.

The answer keys are written by hand from the months' figures, in cents:
  2026-05  bank fee 3,000 to book; an incoming wire of 125,000 the books
           cannot identify                                           1 entry,   0 timing, 1 person -> closed
  2026-06  invoice INV-827 15,000 not in the ledger; DEP-063 410,000
           in transit                                                1 entry,   1 timing, 0 people -> closed
  2026-07  annual license 240,000 for 2026-07..2027-06 expensed at
           once: 11/12 = 220,000 to prepaid; CHK-272 60,000 not cleared
                                                                     1 entry,   1 timing, 0 people -> closed
  2026-08  clean: everything matches and ties out                   0 entries, 0 timing, 0 people -> closed
  2026-09  bank fee 2,500; CHK-291 85,000 not yet cleared            1 entry,   1 timing, 0 people -> closed
  2026-10  INV-866 60,000 not in the ledger; DEP-095 booked 320,000,
           credited 315,000                                          1 entry,   0 timing, 1 person -> closed
  2026-11  the pinned month, unchanged                               3 entries, 2 timing, 1 person -> closed
  2026-12  run 1: bank fee 3,500 and the elapsed Harbor Print prepaid 120,000; DEP-123 520,000 in transit
                                                                     2 entries, 1 timing, 0 people -> open
           run 2: revenue 3,100,000 against expenses 400,000 + 510,000 + (300,000 + 120,000) + 3,500 = 1,333,500,
           so the closing entry credits retained earnings 1,766,500  1 entry                         -> closed
"""

from __future__ import annotations

import uuid
from uuid import UUID

import pytest
from finance_agents.close import books as bk
from finance_agents.close import checks, demo_months, service, wiring
from finance_agents.close.demo_data import demo_source
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry
from finance_agents.contracts import Principal
from finance_agents.gateway import FakeGateway
from langgraph.checkpoint.memory import MemorySaver

ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
GLOBEX = Principal(
    user_id="carol", org_id=UUID("00000000-0000-0000-0000-000000000002"), org_slug="globex", roles=["admin"]
)
ENTITY = "acme-us"
PERIODS = ["2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"]

# period -> one row per run: (entry kinds, timing items, items for a person, status after approving everything)
EXPECTED = {
    "2026-05": [({"bank_fee"}, 0, 1, "closed")],
    "2026-06": [({"unposted_invoice"}, 1, 0, "closed")],
    "2026-07": [({"prepaid_reclass"}, 1, 0, "closed")],
    "2026-08": [(set(), 0, 0, "closed")],
    "2026-09": [({"bank_fee"}, 1, 0, "closed")],
    "2026-10": [({"unposted_invoice"}, 0, 1, "closed")],
    "2026-11": [({"bank_fee", "prepaid_reclass", "unposted_invoice"}, 2, 1, "closed")],
    "2026-12": [({"bank_fee", "elapsed_prepaid"}, 1, 0, "open"), ({"year_end_closing"}, 1, 0, "closed")],
}


def books(period: str) -> bk.Books:
    return demo_source(ALICE, ENTITY, period)


def invariants(b: bk.Books) -> None:
    """What every demo month, committed or generated, must satisfy."""
    assert all(type(v) is int for v in b.trial_balance.values())
    assert sum(b.trial_balance.values()) == 0
    assert b.trial_balance[bk.CASH] == b.book_opening_cents + sum(x.amount_cents for x in b.book_cash)
    assert b.bank_opening_cents == b.book_opening_cents  # the books carry no reconciling item from the month before
    rec = checks.reconcile_bank(b.book_opening_cents, b.book_cash, b.bank_opening_cents, b.bank_lines)
    assert rec.unexplained_cents == 0
    assert checks.tie_out(bk.PAYABLES, b.trial_balance[bk.PAYABLES], b.payables).unexplained_cents == 0
    assert set(b.trial_balance) == set(b.chart)
    assert set(b.activity) <= set(b.chart) and all(b.trial_balance[a] == v for a, v in b.activity.items())


def wire(ledger: MemoryLedger) -> None:
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=demo_source, ledger=ledger),
        checkpointer=MemorySaver(),
        books=demo_source,
    )


@pytest.fixture(autouse=True)
def reset_graph():
    yield
    wiring.configure()


async def close_once(period: str) -> tuple[dict, dict]:
    """(the package, the finished run) for one run of `period`, alice preparing and carol approving every entry."""
    started = await service.start_close(ALICE, ENTITY, period, f"m-{uuid.uuid4().hex}")
    assert started["status"] == "awaiting_approval", started.get("report", {}).get("reason")
    package = started["package"]
    return package, await service.decide(CAROL, started["thread_id"], [e["id"] for e in package["entries"]])


def kinds(package: dict) -> set[str]:
    return {e["source"].split(":")[0] for e in package["entries"]}


# ---------- the books ----------
@pytest.mark.parametrize("period", PERIODS)
def test_every_catalogue_month_is_internally_true(period):
    b = books(period)
    assert (b.entity, b.period) == (ENTITY, period)
    invariants(b)
    assert demo_months.CATALOGUE[period].note  # one plain line says what the month demonstrates


def test_november_is_the_pinned_month_unchanged():
    assert books("2026-11") == bk.demo_books()
    assert books("2026-11") is not books("2026-11")  # a fresh copy on every read, as before


def test_only_december_is_a_year_end_and_carries_retained_earnings():
    assert [checks.is_year_end(books(p)) for p in PERIODS] == [False] * 7 + [True]
    assert books("2026-12").trial_balance[bk.RETAINED_EARNINGS] == 0
    assert all(bk.RETAINED_EARNINGS not in books(p).chart for p in PERIODS[:-1])


def test_the_catalogue_is_acme_us_only():
    for period in PERIODS:
        for who, entity in ((GLOBEX, ENTITY), (ALICE, "acme-uk"), (ALICE, "ACME-US")):
            with pytest.raises(KeyError):
                demo_source(who, entity, period)


# ---------- the real graph, offline ----------
@pytest.mark.parametrize("period", PERIODS)
async def test_each_month_runs_to_its_hand_written_outcome(period):
    wire(MemoryLedger())
    for want_kinds, timing, people, status in EXPECTED[period]:
        package, done = await close_once(period)
        assert kinds(package) == want_kinds
        assert (len(package["timing"]), len(package["needs_a_person"])) == (timing, people)
        assert done["status"] == status, done["report"]["reason"]
        assert done["report"]["trial_balance_sums_to_zero"]
    assert done["report"]["books_source"] == {"kind": "demo", "seed": None, "note": demo_months.CATALOGUE[period].note}


async def test_the_clean_month_closes_on_an_empty_decision():
    wire(MemoryLedger())
    started = await service.start_close(ALICE, ENTITY, "2026-08", "clean")
    assert started["package"]["entries"] == [] and started["package"]["needs_a_person"] == []
    done = await service.decide(CAROL, "clean", [], {})
    assert done["status"] == "closed" and done["report"]["posted"] == []
    assert done["report"]["adjusted_trial_balance"] == books("2026-08").trial_balance


async def test_december_closes_the_year_on_the_second_run_with_the_hand_derived_entry():
    ledger = MemoryLedger()
    wire(ledger)
    first, done = await close_once("2026-12")
    assert "year_end_closing_required" in done["report"]["reason"]
    second, done = await close_once("2026-12")
    (closing,) = second["entries"]
    assert sorted((x["account"], x["debit_cents"], x["credit_cents"]) for x in closing["lines"]) == [
        ("3100", 0, 1_766_500),
        ("4000", 3_100_000, 0),
        ("6000", 0, 400_000),
        ("6100", 0, 510_000),
        ("6200", 0, 420_000),
        ("6900", 0, 3_500),
    ]
    assert sorted(e["source"].split(":")[0] for e in second["posted_earlier"]) == ["bank_fee", "elapsed_prepaid"]
    assert done["status"] == "closed"
    assert not checks.income_statement_balances(done["report"]["adjusted_trial_balance"])


async def test_the_months_chain_each_prior_month_is_the_month_before_after_its_entries():
    """Run in order in one ledger: each month's prior activity and opening cash are the month before's adjusted trial
    balance, as the real graph posted it. May opens the chain; November's prior month is October's, December's
    November's."""
    wire(MemoryLedger())
    for period, after in zip(PERIODS, PERIODS[1:], strict=False):
        _, done = await close_once(period)
        assert done["status"] == "closed"
        adjusted, nxt = done["report"]["adjusted_trial_balance"], books(after)
        assert nxt.prior_activity == {a: adjusted[a] for a in nxt.activity}, after
        assert nxt.book_opening_cents == adjusted[bk.CASH], after
    for _ in EXPECTED["2026-12"]:  # the year-end, with every earlier month's postings already in the same ledger
        _, done = await close_once("2026-12")
    assert done["status"] == "closed"


# ---------- out of order, and twice, in one process ----------
async def test_closing_a_month_twice_in_one_process_is_an_empty_package_then_closed():
    wire(MemoryLedger())
    assert (await close_once("2026-09"))[1]["status"] == "closed"
    again, done = await close_once("2026-09")
    assert again["entries"] == [] and [e["status"] for e in again["posted_earlier"]] == ["posted"]
    assert done["status"] == "closed" and done["report"]["reason"] == ""


async def test_months_closed_out_of_order_still_close():
    """December's year first, then September and October into the same fiscal year: each closes."""
    wire(MemoryLedger())
    for period in ("2026-12", "2026-12", "2026-09", "2026-10"):
        _, done = await close_once(period)
    assert done["status"] == "closed"
    assert (await close_once("2026-09"))[1]["status"] == "closed"


# ---------- the command line ----------
def _cli(*args: str) -> str:
    from finance_agents.close import cli
    from typer.testing import CliRunner

    result = CliRunner().invoke(cli.app, list(args))
    assert result.exit_code == 0, result.output
    return result.output


def test_cli_lists_the_periods():
    out = _cli("periods")
    for period in PERIODS:
        assert period in out and demo_months.CATALOGUE[period].note[:40] in out.replace("\n", " ")
    assert "2025-01" in out and "2027-12" in out


def test_cli_closes_another_month():
    out = _cli("run", "--period", "2026-09")
    assert "CLOSE PACKAGE acme-us 2026-09, prepared by alice" in out and "STATUS: closed" in out


def test_cli_runs_december_twice_and_says_why():
    out = _cli("run", "--period", "2026-12")
    assert out.count("CLOSE PACKAGE acme-us 2026-12") == 2
    assert "second run" in out
    assert out.index("STATUS: open") < out.rindex("STATUS: closed")


def test_cli_says_a_generated_month_is_synthetic():
    out = _cli("run", "--period", "2025-03")
    assert "Synthetic books generated from seed" in out.replace("\n", " ") and "STATUS: closed" in out
