"""One set of ledger rules, run against every adapter: MemoryLedger always, the Go service when LEDGER_TEST_URL
is set (the service is started by its owner, never by this test)."""

from __future__ import annotations

import os
import uuid
from uuid import UUID

import pytest
from finance_agents.close.checks import JournalEntry, JournalLine
from finance_agents.close.ledger import HttpLedger, LedgerError, MemoryLedger
from finance_agents.contracts import Principal

ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
GLOBEX_ADMIN = Principal(user_id="gina", org_id=UUID(int=2), org_slug="globex", groups=[], roles=["admin"])
LINES = [JournalLine(account="6900", debit_cents=3_500), JournalLine(account="1000", credit_cents=3_500)]


@pytest.fixture(params=["memory", "http"])
def ledger(request):
    if request.param == "memory":
        return MemoryLedger()
    if not os.environ.get("LEDGER_TEST_URL"):
        pytest.skip("LEDGER_TEST_URL not set")
    return HttpLedger(os.environ["LEDGER_TEST_URL"])


def entry(entity: str, lines: list[JournalLine] = LINES) -> JournalEntry:
    return JournalEntry(
        id="je_" + uuid.uuid4().hex[:16], entity=entity, period="2026-11", memo="m", source="s", lines=lines
    )


async def refusal(coro) -> str:
    with pytest.raises(LedgerError) as caught:
        await coro
    return caught.value.code


async def test_draft_is_idempotent_and_a_changed_replay_conflicts(ledger):
    e = entry(f"ent-{uuid.uuid4().hex[:8]}")
    first = await ledger.draft(ALICE, "agent:preparer", e)
    assert (await ledger.draft(ALICE, "agent:preparer", e)) == first
    other = e.model_copy(
        update={"lines": [JournalLine(account="6900", debit_cents=1), JournalLine(account="1000", credit_cents=1)]}
    )
    assert await refusal(ledger.draft(ALICE, "agent:preparer", other)) == "id_conflict"


@pytest.mark.parametrize("change", [{"source": "year_end_closing:2026-12"}, {"memo": "a different memo"}])
async def test_a_replay_with_a_different_source_or_memo_conflicts(ledger, change):
    """`source` decides whether an entry counts as a year-end closing entry, so it is part of the entry's identity;
    a memo is what the controller reads, so a silent rewrite of it is a conflict too."""
    entity = f"ent-{uuid.uuid4().hex[:8]}"
    shaped = [JournalLine(account="6900", credit_cents=3_500), JournalLine(account="3100", debit_cents=3_500)]
    e = entry(entity, shaped).model_copy(update={"source": "adjustment:1"})  # a shape the closing source accepts
    stored = await ledger.draft(ALICE, "agent:preparer", e)
    assert await refusal(ledger.draft(ALICE, "agent:preparer", e.model_copy(update=change))) == "id_conflict"
    assert (await ledger.draft(ALICE, "agent:preparer", e)) == stored  # the honest replay still returns it


async def test_a_closing_source_replayed_as_an_ordinary_entry_conflicts_too(ledger):
    entity = f"ent-{uuid.uuid4().hex[:8]}"
    closing = entry(
        entity, [JournalLine(account="6900", credit_cents=3_500), JournalLine(account="3100", debit_cents=3_500)]
    ).model_copy(update={"period": "2026-12", "source": "year_end_closing:2026-12"})
    await ledger.draft(ALICE, "agent:preparer", closing)
    ordinary = closing.model_copy(update={"source": "adjustment:1"})
    assert await refusal(ledger.draft(ALICE, "agent:preparer", ordinary)) == "id_conflict"


async def test_another_tenant_cannot_see_or_post_an_entry(ledger):
    e = entry(f"ent-{uuid.uuid4().hex[:8]}")
    await ledger.draft(ALICE, "agent:preparer", e)
    assert await refusal(ledger.post(GLOBEX_ADMIN, "agent:controller-desk", e.id)) == "not_found"
    assert await ledger.entries(GLOBEX_ADMIN, "agent:controller-desk", e.entity, e.period) == []


async def test_the_preparer_cannot_post_their_own_entry(ledger):
    e = entry(f"ent-{uuid.uuid4().hex[:8]}")
    await ledger.draft(CAROL, "agent:preparer", e)
    assert await refusal(ledger.post(CAROL, "agent:controller-desk", e.id)) == "separation_of_duties"


async def test_posting_twice_keeps_the_first_approver(ledger):
    e = entry(f"ent-{uuid.uuid4().hex[:8]}")
    await ledger.draft(ALICE, "agent:preparer", e)
    first = await ledger.post(CAROL, "agent:controller-desk", e.id)
    # A retried post returns the stored entry unchanged. (The preparer is not used here: over HTTP an analyst
    # is refused the ledger:post scope before the request is ever sent.)
    again = await ledger.post(CAROL, "agent:controller-desk", e.id)
    assert first.status == again.status == "posted" and again.approved_by == "carol"


async def test_a_period_closes_only_without_drafts_and_then_refuses_changes(ledger):
    entity = f"ent-{uuid.uuid4().hex[:8]}"
    e = entry(entity)
    await ledger.draft(ALICE, "agent:preparer", e)
    assert await refusal(ledger.close_period(CAROL, "agent:controller-desk", entity, "2026-11")) == "open_drafts"
    await ledger.post(CAROL, "agent:controller-desk", e.id)
    await ledger.close_period(CAROL, "agent:controller-desk", entity, "2026-11")
    assert await refusal(ledger.draft(ALICE, "agent:preparer", entry(entity))) == "period_closed"
    # An identical replay of a stored draft still returns it after the close.
    assert (await ledger.draft(ALICE, "agent:preparer", e)).status == "posted"
    late = entry(entity)
    assert await refusal(ledger.post(CAROL, "agent:controller-desk", late.id)) == "not_found"


async def test_a_year_end_period_cannot_close_while_income_and_expense_accounts_are_open(ledger):
    entity = f"ent-{uuid.uuid4().hex[:8]}"

    def make(source: str, lines: list[JournalLine]) -> JournalEntry:
        return entry(entity, lines).model_copy(update={"period": "2026-12", "source": source})

    async def post(e: JournalEntry) -> None:
        await ledger.draft(ALICE, "agent:preparer", e)
        await ledger.post(CAROL, "agent:controller-desk", e.id)

    close = lambda: ledger.close_period(CAROL, "agent:controller-desk", entity, "2026-12")  # noqa: E731
    await post(make("bank_fee:1", LINES))
    assert await refusal(close()) == "year_end_closing_required"
    # A closing entry names the account, so the year may close; the same close in another org is its own question.
    await post(
        make(
            "year_end_closing:2026-12",
            [JournalLine(account="6900", credit_cents=3_500), JournalLine(account="3100", debit_cents=3_500)],
        )
    )
    await close()


async def test_an_adjustment_posted_after_the_closing_entry_reopens_the_year(ledger):
    entity = f"ent-{uuid.uuid4().hex[:8]}"

    async def post(source: str, lines: list[JournalLine]) -> None:
        e = entry(entity, lines).model_copy(update={"period": "2026-12", "source": source})
        await ledger.draft(ALICE, "agent:preparer", e)
        await ledger.post(CAROL, "agent:controller-desk", e.id)

    await post("x", LINES)
    await post(
        "year_end_closing:2026-12",
        [JournalLine(account="6900", credit_cents=3_500), JournalLine(account="3100", debit_cents=3_500)],
    )
    await post("late", LINES)
    assert (
        await refusal(ledger.close_period(CAROL, "agent:controller-desk", entity, "2026-12"))
        == "year_end_closing_required"
    )


async def test_a_month_that_is_not_the_year_end_closes_with_income_and_expense_postings(ledger):
    entity = f"ent-{uuid.uuid4().hex[:8]}"
    e = entry(entity)  # 2026-11 against the default December year-end
    await ledger.draft(ALICE, "agent:preparer", e)
    await ledger.post(CAROL, "agent:controller-desk", e.id)
    await ledger.close_period(CAROL, "agent:controller-desk", entity, "2026-11")


async def test_a_closing_entry_may_touch_only_income_statement_accounts_and_retained_earnings(ledger):
    entity = f"ent-{uuid.uuid4().hex[:8]}"

    def closing(lines: list[JournalLine]) -> JournalEntry:
        return entry(entity, lines).model_copy(update={"period": "2026-12", "source": "year_end_closing:2026-12"})

    # Revenue against cash with the closing prefix is not a closing entry, and nothing reaches retained earnings.
    forged = closing([JournalLine(account="4000", debit_cents=100), JournalLine(account="1000", credit_cents=100)])
    assert await refusal(ledger.draft(ALICE, "agent:preparer", forged)) == "invalid_closing_entry"
    equity = closing([JournalLine(account="6900", credit_cents=100), JournalLine(account="3200", debit_cents=100)])
    assert await refusal(ledger.draft(ALICE, "agent:preparer", equity)) == "invalid_closing_entry"
    assert await ledger.entries(ALICE, "agent:preparer", entity, "2026-12") == []
    profit = closing([JournalLine(account="4000", debit_cents=100), JournalLine(account="3100", credit_cents=100)])
    break_even = closing([JournalLine(account="4000", debit_cents=100), JournalLine(account="6900", credit_cents=100)])
    for legitimate in (profit, break_even):
        await ledger.draft(ALICE, "agent:preparer", legitimate)
    # The same lines without the closing source are an ordinary entry.
    plain = forged.model_copy(update={"id": "je_" + uuid.uuid4().hex[:16], "source": "adjustment:1"})
    await ledger.draft(ALICE, "agent:preparer", plain)


async def test_a_forged_closing_entry_cannot_close_the_year(ledger):
    entity = f"ent-{uuid.uuid4().hex[:8]}"
    e = entry(entity, [JournalLine(account="4000", debit_cents=100), JournalLine(account="1000", credit_cents=100)])
    e = e.model_copy(update={"period": "2026-12", "source": "year_end_closing:2026-12"})
    assert await refusal(ledger.draft(ALICE, "agent:preparer", e)) == "invalid_closing_entry"
    revenue = entry(
        entity, [JournalLine(account="1000", debit_cents=100), JournalLine(account="4000", credit_cents=100)]
    )
    revenue = revenue.model_copy(update={"period": "2026-12"})
    await ledger.draft(ALICE, "agent:preparer", revenue)
    await ledger.post(CAROL, "agent:controller-desk", revenue.id)
    assert (
        await refusal(ledger.close_period(CAROL, "agent:controller-desk", entity, "2026-12"))
        == "year_end_closing_required"
    )
