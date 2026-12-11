"""Year-end close through the two-run graph: adjusting entries first, then the closing entry, then nothing posts."""

# ruff: noqa: F401, F811  (the autouse fixture is imported)
from __future__ import annotations

import pytest
from close_year_end_helpers import (
    ALICE,
    BLOCKER,
    CAROL,
    DANA,
    ELAPSED,
    INVOICE,
    PERIOD,
    RE,
    approve_all,
    december,
    lines,
    reset_graph,
    run,
    wire,
)
from finance_agents.close import books as bk
from finance_agents.close import checks, service
from finance_agents.close.ledger import LedgerError, MemoryLedger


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


async def test_a_posted_adjustment_run_two_does_not_rediscover_leaves_the_year_open():
    """Run one posts the INV-881 adjustment; the source then drops the invoice, so run two drafts the closing entry from
    the static books alone (6200 at $1,500.00, not $3,900.00). It posts, but the close-period tool applies every posted
    entry to the books, finds 6200 still holding $2,400.00 and refuses: the wrong closing entry stays posted, the period
    stays open, and nothing corrects or reverses it."""
    ledger = MemoryLedger()
    wire(december(INVOICE), ledger)
    assert (await approve_all(await run()))["status"] == "open"

    wire(december(), ledger)  # the same ledger; the invoice is gone from the source list
    second = await run()
    (closing,) = second["package"]["entries"]
    assert second["package"]["posted_earlier"] == []  # the run-one entry is not rediscovered
    assert ("6200", 0, 150_000) in lines(closing) and ("3100", 0, 1_640_000) in lines(closing)  # without the invoice
    done = await approve_all(second)
    assert done["status"] == "open" and done["report"]["reason"] == "close_period: year_end_closing_required"
    assert [p["id"] for p in done["report"]["posted"] if p["ok"]] == [closing["id"]]  # the wrong entry IS posted
    stored = await ledger.entries(CAROL, "t", "acme-us", PERIOD)
    assert sorted((e.source, e.status) for e in stored) == [
        ("unposted_invoice:INV-881", "posted"),
        ("year_end_closing:2026-12", "posted"),
    ]
    assert checks.income_statement_balances(checks.apply_entries(december().trial_balance, stored)) == {
        "6200": 240_000
    }  # the residual the close-period tool sees
    # The report adjusts only this run's books and entries, so it shows the income statement cleared.
    assert not checks.income_statement_balances(done["report"]["adjusted_trial_balance"])
