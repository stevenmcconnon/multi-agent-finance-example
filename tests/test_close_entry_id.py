"""A proposed entry's id covers every field the ledger treats as identity (close/ledger.py `_same`), so a corrected
memo is a new draft, never an `id_conflict` with the old one."""

from __future__ import annotations

from close_helpers import ALICE, ENTITY, PERIOD
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry
from finance_agents.contracts import ToolCall
from finance_agents.harness.runner import run_tool

LINES = [
    {"account": "6900", "debit_cents": 3_500, "credit_cents": 0},
    {"account": "1000", "debit_cents": 0, "credit_cents": 3_500},
]


def _entry(memo: str) -> dict:
    return {"entity": ENTITY, "period": PERIOD, "memo": memo, "source": "bank_fee:2026-11-30:-3500", "lines": LINES}


async def test_a_corrected_memo_is_a_new_draft_and_the_same_proposal_is_the_same_entry():
    registry = close_registry(ledger=MemoryLedger())

    async def propose(memo: str):
        return await run_tool(ALICE, ToolCall(tool="propose_journal_entry", arguments=_entry(memo)), "t", registry)

    first, again, corrected = await propose("Bank fee"), await propose("Bank fee"), await propose("Bank service fee")
    assert first.ok and again.ok and corrected.ok, (first.error, again.error, corrected.error)
    assert again.output["id"] == first.output["id"]  # asking twice cannot draft twice
    assert corrected.output["id"] != first.output["id"]  # was the same id, refused by the ledger as id_conflict
    assert corrected.output["memo"] == "Bank service fee"
