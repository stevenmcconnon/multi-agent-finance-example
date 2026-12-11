"""Year-end enforcement at the tool and ledger doors: close_period waits for a posted closing entry."""

from __future__ import annotations

import pytest
from close_year_end_helpers import ALICE, CAROL, ELAPSED, PERIOD, december
from finance_agents.close import checks
from finance_agents.close.ledger import LedgerError, MemoryLedger
from finance_agents.close.tools import ClosePeriodTool, SubledgerTieoutTool, demo_source
from finance_agents.contracts import ToolCall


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
