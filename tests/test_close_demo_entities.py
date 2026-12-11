"""The two further entities of the demo organization (close/demo_retail.py, close/demo_labs.py), offline.

Each month runs through the real graph with a decision written by hand: carol approves every entry except the one
named below, which she rejects. The answer keys are written by hand from the months' figures, in cents:

acme-retail (Acme Retail, a second operating company: card settlements, a store lease)
  2026-07  terminal rental fee 4,500 at the bank only; DEP-R74 640,000 in transit
                                                              1 entry (bank_fee),   1 timing, 0 people -> closed
  2026-08  INV-LP-4410 35,000 not in the ledger; an ACH credit of 212,000 nobody can name
                                                              1 entry (invoice),    0 timing, 1 person -> closed
  2026-09  chargeback fee 2,500; INV4471 185,000 is INV-4471, already posted, keyed again: reject it
                                                              2 entries, 1 rejected,                   -> open
  2026-10  a year of point-of-sale software, 1,080,000 for 2026-10..2027-09: 11/12 = 990,000 to prepaid;
           CHK-1102 48,000 not cleared                        1 entry (reclass),    1 timing, 0 people -> closed
  2026-11  payables hold 187,500 for INV-4520, the ledger 175,000: 12,500 nothing explains  -> blocked

acme-labs (Acme Labs, a small research subsidiary that bills its parent and runs at a loss)
  2026-09  incoming wire fee 2,000                            1 entry (bank_fee),   0 timing, 0 people -> closed
  2026-10  INV-CL-310 22,000 and QH-2290 640,000 not in the ledger; QH-2290 is billed to Acme US: reject it
                                                              2 entries, 1 rejected,                   -> open
  2026-11  INV-GC-1104 24,000 not in the ledger; CHK-5111 145,000 not cleared; a 50,000 deposit nobody can name
                                                              1 entry (invoice),    1 timing, 1 person -> closed
  2026-12  fiscal year-end, nothing to adjust: revenue 300,000 against expenses 180,000 + 60,000 + 150,000 + 1,500 =
           391,500, a loss of 91,500 that the closing entry debits to retained earnings; DEP-L122 200,000 in transit
                                                              1 entry (closing),    1 timing, 0 people -> closed
"""

from __future__ import annotations

import uuid

import pytest
from finance_agents.close import books as bk
from finance_agents.close import checks, demo_labs, demo_retail, feedback, service
from finance_agents.close.demo_data import demo_source
from finance_agents.close.ledger import MemoryLedger
from test_close_demo_months import ALICE, CAROL, GLOBEX, invariants, kinds, wire

# entity -> period -> (entry kinds, timing items, items for a person, the source of the entry carol rejects, status)
EXPECTED: dict[str, dict[str, tuple[set[str], int, int, str | None, str]]] = {
    "acme-retail": {
        "2026-07": ({"bank_fee"}, 1, 0, None, "closed"),
        "2026-08": ({"unposted_invoice"}, 0, 1, None, "closed"),
        "2026-09": ({"bank_fee", "unposted_invoice"}, 0, 0, "unposted_invoice:INV4471", "open"),
        "2026-10": ({"prepaid_reclass"}, 1, 0, None, "closed"),
    },
    "acme-labs": {
        "2026-09": ({"bank_fee"}, 0, 0, None, "closed"),
        "2026-10": ({"unposted_invoice"}, 0, 0, "unposted_invoice:QH-2290", "open"),
        "2026-11": ({"unposted_invoice"}, 1, 1, None, "closed"),
        "2026-12": ({"year_end_closing"}, 1, 0, None, "closed"),
    },
}
BLOCKED = {("acme-retail", "2026-11")}


@pytest.fixture(autouse=True)
def quiet_feedback(monkeypatch, tmp_path):
    """Rejections in these tests go to a temporary file, not data/close_feedback.jsonl."""
    monkeypatch.setattr(feedback, "FEEDBACK_FILE", tmp_path / "rejections.jsonl")


CATALOGUES = {"acme-retail": demo_retail.CATALOGUE, "acme-labs": demo_labs.CATALOGUE}
MONTHS = [(e, p) for e, months in CATALOGUES.items() for p in months]


async def close_once(entity: str, period: str, reject: str | None = None) -> tuple[dict, dict]:
    """(the package, the finished run): alice prepares, carol approves every entry but the one whose source is
    `reject`."""
    started = await service.start_close(ALICE, entity, period, f"e-{uuid.uuid4().hex}")
    assert started["status"] == "awaiting_approval", started.get("report", {}).get("reason")
    package = started["package"]
    rejected = {e["id"]: "rejected in the test" for e in package["entries"] if e["source"] == reject}
    assert bool(rejected) == bool(reject), (entity, period, [e["source"] for e in package["entries"]])
    approved = [e["id"] for e in package["entries"] if e["id"] not in rejected]
    return package, await service.decide(CAROL, started["thread_id"], approved, rejected)


def test_each_entity_has_four_to_six_months_with_a_note_and_its_own_name():
    for module in (demo_retail, demo_labs):
        assert 4 <= len(module.CATALOGUE) <= 6 and module.NAME and module.ENTITY.startswith("acme-")
        assert all(m.note for m in module.CATALOGUE.values())
    assert sorted(MONTHS) == sorted([*((e, p) for e, ps in EXPECTED.items() for p in ps), *BLOCKED])


@pytest.mark.parametrize("entity,period", MONTHS)
def test_every_month_is_internally_true_except_the_planted_blocker(entity, period):
    b = demo_source(ALICE, entity, period)
    assert (b.entity, b.period) == (entity, period)
    if (entity, period) not in BLOCKED:
        invariants(b)
        return
    with pytest.raises(AssertionError):  # the payables subledger does not tie: that is the month's point
        invariants(b)
    tie = checks.tie_out(bk.PAYABLES, b.trial_balance[bk.PAYABLES], b.payables)
    assert (tie.unexplained_cents, tie.unposted) == (12_500, [])


def test_only_the_named_organization_reads_the_entities():
    for entity, period in MONTHS:
        with pytest.raises(KeyError):
            demo_source(GLOBEX, entity, period)


@pytest.mark.parametrize("entity,period", [(e, p) for e, ms in EXPECTED.items() for p in ms])
async def test_each_month_runs_to_its_hand_written_decision_and_outcome(entity, period):
    wire(MemoryLedger())
    want_kinds, timing, people, reject, status = EXPECTED[entity][period]
    package, done = await close_once(entity, period, reject)
    assert kinds(package) == want_kinds
    assert (len(package["timing"]), len(package["needs_a_person"])) == (timing, people)
    assert done["status"] == status, done["report"]["reason"]
    assert done["report"]["trial_balance_sums_to_zero"]
    assert done["report"]["books_source"]["note"] == CATALOGUES[entity][period].note


async def test_the_blocked_month_stops_before_approval_and_names_the_difference():
    wire(MemoryLedger())
    out = await service.start_close(ALICE, "acme-retail", "2026-11", "blocked")
    assert out["status"] == "blocked" and "package" not in out
    report = out["report"]
    blockers = [f for f in report["findings"] if f["level"] == "blocker"]
    assert [(f["kind"], f["id"], f["amount_cents"]) for f in blockers] == [
        ("unexplained_difference", "unexplained_difference:payables", 12_500)
    ]
    assert report["entries"] == [] and report["posted"] == []


async def test_the_rejected_entries_are_the_ones_a_careful_approver_would_refuse():
    """What the approver sees in the package names the problem; the month's note says why."""
    wire(MemoryLedger())
    retail, _ = await close_once("acme-retail", "2026-09", "unposted_invoice:INV4471")
    memos = {e["source"]: e["memo"] for e in retail["entries"]}
    assert memos["unposted_invoice:INV4471"] == "Invoice INV4471 Lane & Pike Bookkeeping"
    labs, _ = await close_once("acme-labs", "2026-10", "unposted_invoice:QH-2290")
    memos = {e["source"]: e["memo"] for e in labs["entries"]}
    assert sorted(memos) == ["unposted_invoice:INV-CL-310", "unposted_invoice:QH-2290"]
    assert memos["unposted_invoice:QH-2290"] == "Invoice QH-2290 Quarry Hill Instruments, bill to Acme US"
    assert "INV-4471" in demo_retail.CATALOGUE["2026-09"].note and "Acme US" in demo_labs.CATALOGUE["2026-10"].note


async def test_the_labs_year_end_closes_in_one_run_and_books_a_loss():
    wire(MemoryLedger())
    package, done = await close_once("acme-labs", "2026-12")
    (closing,) = package["entries"]
    assert sorted((x["account"], x["debit_cents"], x["credit_cents"]) for x in closing["lines"]) == [
        ("3100", 91_500, 0),
        ("4000", 300_000, 0),
        ("6000", 0, 180_000),
        ("6100", 0, 60_000),
        ("6200", 0, 150_000),
        ("6900", 0, 1_500),
    ]
    assert done["status"] == "closed"
    assert not checks.income_statement_balances(done["report"]["adjusted_trial_balance"])


@pytest.mark.parametrize("entity", list(EXPECTED))
async def test_the_months_chain_through_the_decisions_written_by_hand(entity):
    """Run in order in one ledger with the hand-written decision: each month's prior activity and opening cash are the
    month before's books after the entries carol approved (a rejected entry never posts)."""
    wire(MemoryLedger())
    periods = sorted(CATALOGUES[entity])
    for period, after in zip(periods, periods[1:], strict=False):
        if (entity, period) in BLOCKED:
            continue
        _, done = await close_once(entity, period, EXPECTED[entity][period][3])
        assert done["status"] == EXPECTED[entity][period][4]
        adjusted, nxt = done["report"]["adjusted_trial_balance"], demo_source(ALICE, entity, after)
        assert nxt.prior_activity == {a: adjusted[a] for a in nxt.activity}, after
        assert nxt.book_opening_cents == adjusted[bk.CASH], after
