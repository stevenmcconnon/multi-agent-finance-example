"""The year-end closing entry (close/year_end.py, close/checks.py, docs/CLOSE.md section 18).

The answer keys are written by hand from the pinned books, not copied from a run. Clean December, in cents:
  revenue 4000      -3,000,000   (a credit)
  rent 6000            400,000
  software 6100        810,000
  professional 6200    150,000
  expenses            1,360,000  ->  net result 3,000,000 - 1,360,000 = 1,640,000 profit.
The closing entry debits revenue 3,000,000 and credits each expense, then credits retained earnings 1,640,000.
"""

from __future__ import annotations

import random
import sys
import uuid
from pathlib import Path
from uuid import UUID

import pytest
from finance_agents.close import books as bk
from finance_agents.close import checks, service, wiring
from finance_agents.close.ledger import LedgerError, MemoryLedger
from finance_agents.close.tools import ClosePeriodTool, SubledgerTieoutTool, close_registry, demo_source
from finance_agents.contracts import Principal, ToolCall
from finance_agents.gateway import FakeGateway
from langgraph.checkpoint.memory import MemorySaver

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals" / "close"))  # the scenario builders live there
import close_books  # noqa: E402

ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
DANA = Principal(
    user_id="dana", org_id=ORG, org_slug="acme", groups=["finance"], roles=["admin"]
)  # may prepare and post
PERIOD = "2026-12"
RE = bk.RETAINED_EARNINGS


def december(*mutations: tuple) -> bk.Books:
    """The clean pinned month, moved to December, with named mutations applied."""
    b = close_books.clean_month()
    close_books.set_year_end(b, month=12, period=PERIOD)
    for fn, kwargs in mutations:
        fn(b, **kwargs)
    return b


INVOICE = (
    close_books.add_unposted_invoice,
    dict(number="INV-881", vendor="Dunn & Co", cents=240_000, expense_account="6200"),
)
ELAPSED = (
    close_books.add_prepaid_item,
    dict(memo="Harbor Print service contract", cents=120_000, expense_account="6200", service_end="2026-12-31"),
)
BLOCKER = (close_books.shift_bank_opening, dict(cents=5_000))


def lines(entry: dict) -> list[tuple[str, int, int]]:
    return sorted((x["account"], x["debit_cents"], x["credit_cents"]) for x in entry["lines"])


# ---------- the arithmetic ----------
def test_closing_entry_for_clean_december():
    got = checks.closing_entry_lines(december().trial_balance)
    assert sorted((x.account, x.debit_cents, x.credit_cents) for x in got) == [
        ("3100", 0, 1_640_000),
        ("4000", 3_000_000, 0),
        ("6000", 0, 400_000),
        ("6100", 0, 810_000),
        ("6200", 0, 150_000),
    ]


def test_a_loss_debits_retained_earnings():
    # revenue 1,000 credit, expenses 3,000 debit: the year lost 2,000
    tb = {"4000": -100_000, "6000": 300_000, "1000": -200_000}
    got = {x.account: (x.debit_cents, x.credit_cents) for x in checks.closing_entry_lines(tb)}
    assert got == {"4000": (100_000, 0), "6000": (0, 300_000), RE: (200_000, 0)}


def test_nothing_to_close_is_no_entry():
    assert checks.closing_entry_lines({"1000": 5, "2000": -5}) == []
    assert checks.closing_entry_lines({"4000": -100, "6000": 100}) != []  # a break-even year still clears its accounts
    assert [x.account for x in checks.closing_entry_lines({"4000": -100, "6000": 100})] == ["4000", "6000"]


def test_closing_entry_balances_and_zeroes_the_income_statement_for_any_books():
    rng = random.Random(7)
    for _ in range(200):
        tb = {
            a: rng.randint(-5_000_000, 5_000_000)
            for a in ("1000", "2000", "3000", "4000", "4100", "6000", "6100", "6900")
        }
        entry = checks.JournalEntry(
            id="x", entity="e", period=PERIOD, memo="m", source="s", lines=checks.closing_entry_lines(tb)
        )
        if entry.lines:
            assert sum(x.debit_cents for x in entry.lines) == sum(x.credit_cents for x in entry.lines)
            assert not checks.income_statement_balances(checks.apply_entries(tb, [entry]))
            assert sum(checks.apply_entries(tb, [entry]).values()) == sum(
                tb.values()
            )  # the whole trial balance is unmoved


def test_account_types_follow_the_chart_numbering():
    assert [bk.account_type(a) for a in ("1000", "2000", "3100", "4000", "6900")] == [
        "asset",
        "liability",
        "equity",
        "revenue",
        "expense",
    ]


def test_elapsed_prepaids():
    def item(end: str, cents: int = 100) -> bk.PrepaidItem:
        return bk.PrepaidItem(
            memo=end, remaining_cents=cents, expense_account="6200", service_end=bk.dt.date.fromisoformat(end)
        )

    schedule = [item("2026-12-31"), item("2026-12-01"), item("2026-01-31"), item("2027-01-01"), item("2026-12-31", 0)]
    assert [i.memo for i in checks.elapsed_prepaids(schedule, PERIOD)] == ["2026-12-31", "2026-12-01", "2026-01-31"]


# ---------- the tools ----------
async def test_tieout_lists_elapsed_prepaids_only_at_a_year_end():
    books = december(ELAPSED)
    out = await SubledgerTieoutTool(lambda *_: books).run(
        ALICE, ToolCall(tool="subledger_tieout", arguments={"entity": "acme-us", "period": PERIOD})
    )
    assert [i["memo"] for i in out.output["elapsed_prepaids"]] == ["Harbor Print service contract"]
    books.fiscal_year_end_month = 11  # December is an ordinary month for an entity whose year ends in November
    out = await SubledgerTieoutTool(lambda *_: books).run(
        ALICE, ToolCall(tool="subledger_tieout", arguments={"entity": "acme-us", "period": PERIOD})
    )
    assert out.output["elapsed_prepaids"] == []


async def test_year_cannot_close_until_the_closing_entry_is_posted_and_then_nothing_posts_to_it():
    books, ledger = december(), MemoryLedger()
    tool = ClosePeriodTool(ledger, lambda *_: books)
    args = {"entity": "acme-us", "period": PERIOD}
    refused = await tool.run(CAROL, ToolCall(tool="close_period", arguments=args))
    assert (refused.ok, refused.error) == (False, "year_end_closing_required")
    lines_ = checks.closing_entry_lines(books.trial_balance)
    entry = checks.JournalEntry(
        id="je_close", entity="acme-us", period=PERIOD, memo="close", source="year_end_closing:2026-12", lines=lines_
    )
    await ledger.draft(ALICE, "agent:preparer", entry)
    still = await tool.run(CAROL, ToolCall(tool="close_period", arguments=args))
    assert still.error == "year_end_closing_required"  # drafted is not posted
    await ledger.post(CAROL, "agent:controller-desk", "je_close")
    assert (await tool.run(CAROL, ToolCall(tool="close_period", arguments=args))).ok
    late = entry.model_copy(update={"id": "je_late", "source": "late"})
    with pytest.raises(LedgerError) as err:
        await ledger.draft(ALICE, "agent:preparer", late)
    assert err.value.code == "period_closed"


async def test_a_month_that_is_not_the_year_end_closes_as_before():
    ledger = MemoryLedger()
    out = await ClosePeriodTool(ledger, demo_source).run(
        CAROL, ToolCall(tool="close_period", arguments={"entity": "acme-us", "period": "2026-11"})
    )
    assert out.ok


# ---------- the close, end to end ----------
def wire(books: bk.Books, ledger: MemoryLedger) -> None:
    source = lambda _p, _e, _per: books.model_copy(deep=True)  # noqa: E731 a fresh copy per read
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=source, ledger=ledger),
        checkpointer=MemorySaver(),
        books=source,
    )


@pytest.fixture(autouse=True)
def reset_graph():
    yield
    wiring.configure()


async def run(who: Principal = ALICE) -> dict:
    return await service.start_close(who, "acme-us", PERIOD, f"ye-{uuid.uuid4()}")


async def approve_all(thread_out: dict, approver: Principal = CAROL) -> dict:
    return await service.decide(approver, thread_out["thread_id"], [e["id"] for e in thread_out["package"]["entries"]])


async def test_run_one_posts_the_adjusting_entry_and_leaves_the_year_open():
    """Works with or without the year_end node: the sequencing guard is the close_period door."""
    ledger = MemoryLedger()
    wire(december(INVOICE), ledger)
    first = await run()
    assert [lines(e) for e in first["package"]["entries"]] == [[("2000", 0, 240_000), ("6200", 240_000, 0)]]
    done = await approve_all(first)
    assert done["status"] == "open" and "year_end_closing_required" in done["report"]["reason"]
    assert [e.status for e in await ledger.entries(CAROL, "t", "acme-us", PERIOD)] == ["posted"]


async def test_clean_december_closes_in_one_approval_with_the_hand_derived_entry():
    ledger = MemoryLedger()
    wire(december(), ledger)
    first = await run()
    (closing,) = first["package"]["entries"]
    assert closing["source"] == "year_end_closing:2026-12"
    assert lines(closing) == [
        ("3100", 0, 1_640_000),
        ("4000", 3_000_000, 0),
        ("6000", 0, 400_000),
        ("6100", 0, 810_000),
        ("6200", 0, 150_000),
    ]
    assert first["package"]["review"]["year_end"]["closing_entry"] == "proposed"
    done = await approve_all(first)
    assert done["status"] == "closed"
    stored = await ledger.entries(CAROL, "t", "acme-us", PERIOD)
    assert [e.status for e in stored] == ["posted"] and stored[0].approved_by == "carol"
    assert not checks.income_statement_balances(checks.apply_entries(december().trial_balance, stored))


async def test_closing_amount_includes_the_unposted_invoice_only_after_it_posts():
    """Revenue 3,000,000; expenses 400,000 + 810,000 + (150,000 + 240,000 invoice) = 1,600,000; profit 1,400,000."""
    ledger = MemoryLedger()
    wire(december(INVOICE), ledger)
    first = await run()
    assert [e["source"] for e in first["package"]["entries"]] == [
        "unposted_invoice:INV-881"
    ]  # no closing entry beside it
    assert first["package"]["review"]["year_end"]["closing_entry"] == "held"
    assert RE not in {x["account"] for e in first["package"]["entries"] for x in e["lines"]}
    assert (await approve_all(first))["status"] == "open"

    second = await run()
    (closing,) = second["package"]["entries"]  # the second approval holds the closing entry and nothing else
    assert closing["source"] == "year_end_closing:2026-12" and closing["status"] == "draft"
    assert lines(closing) == [
        ("3100", 0, 1_400_000),
        ("4000", 3_000_000, 0),
        ("6000", 0, 400_000),
        ("6100", 0, 810_000),
        ("6200", 0, 390_000),
    ]
    # the invoice posted in run one is calculation history: shown, never offered for approval again
    (earlier,) = second["package"]["posted_earlier"]
    assert (earlier["source"], earlier["status"], earlier["approved_by"]) == (
        "unposted_invoice:INV-881",
        "posted",
        "carol",
    )
    assert second["package"]["trial_balance"]["before"]["6200"] == 150_000 + 240_000  # after the earlier entry
    done = await approve_all(second)
    assert done["status"] == "closed" and [p["id"] for p in done["report"]["posted"]] == [closing["id"]]
    assert [e["source"] for e in done["report"]["posted_earlier"]] == ["unposted_invoice:INV-881"]
    assert not checks.income_statement_balances(done["report"]["adjusted_trial_balance"])
    assert done["report"]["trial_balance_sums_to_zero"]


def _break_even(b: bk.Books) -> None:
    """Revenue falls 1,640,000 to 1,360,000, the expenses' sum; equity takes the other side, so the books balance."""
    b.trial_balance["4000"] += 1_640_000
    b.trial_balance["3000"] -= 1_640_000


async def test_a_break_even_year_counts_every_account_and_says_break_even():
    """Revenue 1,360,000 against expenses 400,000 + 810,000 + 150,000: net zero, so no retained-earnings line and the
    four income-statement accounts (4000, 6000, 6100, 6200) are all counted."""
    ledger = MemoryLedger()
    wire(december((_break_even, {})), ledger)
    first = await run()
    (closing,) = first["package"]["entries"]
    assert RE not in {x["account"] for x in closing["lines"]} and len(closing["lines"]) == 4
    assert closing["finding"]["evidence"]["accounts"] == 4 and closing["finding"]["evidence"]["net_result_cents"] == 0
    assert "4 income and expense accounts" in closing["why"] and "break-even" in closing["why"]
    assert "loss" not in closing["why"] and "profit" not in closing["why"]
    assert (await approve_all(first))["status"] == "closed"


async def test_profit_and_loss_years_name_their_result_and_count_only_the_income_statement():
    ledger = MemoryLedger()
    wire(december(), ledger)
    (closing,) = (await run())["package"]["entries"]
    assert closing["finding"]["evidence"]["accounts"] == 4 and "$16,400.00 profit" in closing["why"]


async def test_an_earlier_posted_entry_named_in_the_second_decision_is_refused():
    ledger = MemoryLedger()
    wire(december(INVOICE), ledger)
    first = await run()
    (invoice,) = first["package"]["entries"]
    assert (await approve_all(first))["status"] == "open"
    second = await run()
    with pytest.raises(service.DecisionRefused) as refused:
        await service.decide(
            CAROL, second["thread_id"], [invoice["id"], *(e["id"] for e in second["package"]["entries"])]
        )
    assert refused.value.code == "invalid_decision"
    assert (await service.status(CAROL, second["thread_id"]))["status"] == "awaiting_approval"


async def test_an_elapsed_prepaid_is_expensed_first_and_the_closing_entry_follows():
    """Prepaid 1,200.00 is charged to professional fees: expenses 400,000 + 810,000 + (150,000 + 120,000) = 1,480,000
    against revenue 3,000,000, so retained earnings is credited 1,520,000."""
    ledger = MemoryLedger()
    wire(december(ELAPSED), ledger)
    first = await run()
    assert [lines(e) for e in first["package"]["entries"]] == [[("1400", 0, 120_000), ("6200", 120_000, 0)]]
    assert (await approve_all(first))["status"] == "open"
    second = await run()
    closing = next(e for e in second["package"]["entries"] if e["source"] == "year_end_closing:2026-12")
    assert ("3100", 0, 1_520_000) in lines(closing) and ("6200", 0, 270_000) in lines(closing)


async def test_no_closing_entry_while_a_blocker_is_open():
    ledger = MemoryLedger()
    wire(december(BLOCKER), ledger)
    first = await run()
    assert first["status"] == "blocked" and "package" not in first
    assert await ledger.entries(CAROL, "t", "acme-us", PERIOD) == []


async def test_the_preparer_cannot_approve_the_closing_entry():
    ledger = MemoryLedger()
    wire(december(), ledger)
    first = await run(DANA)
    with pytest.raises(
        service.DecisionRefused
    ) as refused:  # dana prepared it; Cedar lets an admin decide, the graph not
        await approve_all(first, approver=DANA)
    assert refused.value.code == "preparer_cannot_decide"
    assert [e.status for e in await ledger.entries(CAROL, "t", "acme-us", PERIOD)] == ["draft"]
    assert (await approve_all(first, approver=CAROL))["status"] == "closed"


async def test_after_the_year_closes_nothing_more_posts():
    ledger = MemoryLedger()
    wire(december(), ledger)
    assert (await approve_all(await run()))["status"] == "closed"
    with pytest.raises(LedgerError) as err:
        await ledger.draft(
            ALICE,
            "agent:preparer",
            checks.JournalEntry(
                id="je_x",
                entity="acme-us",
                period=PERIOD,
                memo="m",
                source="s",
                lines=[
                    checks.JournalLine(account="1000", debit_cents=1),
                    checks.JournalLine(account="3000", credit_cents=1),
                ],
            ),
        )
    assert err.value.code == "period_closed"


async def test_a_closing_entry_already_posted_is_history_not_a_second_decision():
    ledger = MemoryLedger()
    wire(december(), ledger)
    assert (await approve_all(await run()))["status"] == "closed"
    again = await run()  # the same period once more: the closing entry comes back from the ledger as posted
    assert again["package"]["entries"] == []
    assert [e["source"] for e in again["package"]["posted_earlier"]] == ["year_end_closing:2026-12"]
    assert again["package"]["review"]["year_end"]["closing_entry"] == "posted"
