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
