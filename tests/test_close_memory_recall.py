"""Close memory recall: earlier closes label later entries, patterns stay labels, and a close never cites itself."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

import json

from close_memory_helpers import CAROL, FIELD, NOTE, close, fresh, month, without_memory
from finance_agents.close import memory, service


async def test_a_rejection_and_approvals_in_october_label_the_similar_entries_in_november():
    first, done = await close(month(3_500, "INV-900"), "2026-10", "m-oct", reject={"bank_fee": NOTE})
    assert all(FIELD not in e for e in first["entries"])  # a first close with empty memory carries no memory field
    assert done and done["status"] == "open"  # the rejected fee stays a draft, so October stays open

    second, _ = await close(month(4_200, "INV-901"), "2026-11", "m-nov", decide=False)
    fee = next(e for e in second["entries"] if e["source"].startswith("bank_fee"))
    invoice = next(e for e in second["entries"] if e["source"].startswith("unposted_invoice"))
    (rejected,) = fee[FIELD]["rejected_before"]
    assert rejected == {
        "period": "2026-10",
        "decided_by": "carol",
        "decided_on": rejected["decided_on"],
        "note": NOTE,
        "remembered_as": "a note",
        "same_vendor": True,
        "same_amount_band": True,
    }
    assert "approved_before" not in fee[FIELD]
    assert invoice[FIELD]["approved_before"]["label"] == "approved 1 time before"
    assert invoice[FIELD]["approved_before"]["last_decided_by"] == "carol"
    assert "rejected_before" not in invoice[FIELD]
    print("\nNovember bank fee:", json.dumps(fee[FIELD], indent=1))  # shown by `pytest -s`, for the walkthrough
    print("November invoice:", json.dumps(invoice[FIELD], indent=1))

    # the entries are what an empty memory proposes: same ids, accounts and amounts, still waiting for a person
    memory.configure(memory.InMemoryMemory())
    bare, _ = await close(month(4_200, "INV-901"), "2026-11", "m-nov-bare", decide=False)
    assert without_memory(second) == without_memory(bare)


async def test_a_pattern_approved_many_times_is_a_label_never_an_approval():
    for i in range(memory.KEEP + 2):  # eight closes approved the same invoice from the same vendor
        await close(month(3_000 + i, f"INV-{i}"), f"2026-0{i + 1}" if i < 9 else "2026-10", f"many-{i}")
    package, _ = await close(month(9_900, "INV-99"), "2026-11", "gate", decide=False)
    invoice = next(e for e in package["entries"] if e["source"].startswith("unposted_invoice"))
    assert invoice[FIELD]["approved_before"]["or_more"] and "or more" in invoice[FIELD]["approved_before"]["label"]
    assert all(e["status"] == "draft" for e in package["entries"])  # nothing is posted before a person decides
    assert (await service.status(CAROL, "gate"))["status"] == "awaiting_approval"


async def test_a_close_recalls_earlier_periods_only_never_its_own_or_a_later_one():
    await close(month(3_500, "INV-1", variance=True), "2026-10", "t-own", reject={"bank_fee": NOTE})
    same, _ = await close(month(3_500, "INV-1", variance=True), "2026-10", "t-same", decide=False)
    earlier, _ = await close(month(3_500, "INV-1", variance=True), "2026-09", "t-earlier", decide=False)
    assert FIELD not in json.dumps(same) and FIELD not in json.dumps(earlier)  # a close does not cite itself
