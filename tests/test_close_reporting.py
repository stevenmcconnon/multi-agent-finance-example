"""Close report and package: distinct findings, the number gate on commentary, and carried-forward variances."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

from close_helpers import ALICE, CAROL, ENTITY, FEE, PERIOD, _changed, _LaxVerifier, reset_graph, setup
from finance_agents.close import books as bk
from finance_agents.close import service


async def test_two_identical_same_day_fees_are_two_entries_and_the_report_agrees_with_the_ledger():
    second_fee = bk.CashLine(date="2026-11-30", amount_cents=-FEE, memo="Monthly service fee")
    ledger = setup(_changed(lambda b: b.bank_lines.append(second_fee)))
    started = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    package = started["package"]
    fees = [e for e in package["entries"] if e["lines"][0]["account"] == bk.BANK_FEES]
    assert [e["source"] for e in fees] == ["bank_fee:2026-11-30:-3500", "bank_fee:2026-11-30:-3500#2"]
    assert len({e["id"] for e in fees}) == 2 and package["review"]["entries_checked"] == 4
    done = await service.decide(CAROL, "t1", [e["id"] for e in package["entries"]])
    stored = await ledger.entries(CAROL, "t", ENTITY, PERIOD)
    assert done["status"] == "closed" and sorted(e.status for e in stored) == ["posted"] * 4
    adjusted = done["report"]["adjusted_trial_balance"]
    assert adjusted["1000"] == 6_417_000 - 2 * FEE and adjusted["6900"] == 2 * FEE
    cash_credits = sum(x.credit_cents for e in stored for x in e.lines if x.account == bk.CASH)
    assert 6_417_000 - adjusted["1000"] == cash_credits  # the report and the ledger say the same thing


async def test_identical_prepaid_lines_and_unidentified_items_each_keep_their_own_finding(monkeypatch):
    def twice(b):
        b.expense_detail.append(b.expense_detail[1].model_copy())  # the same annual license line again
        b.bank_lines += [bk.CashLine(date="2026-11-29", amount_cents=-50_000, memo="Card payment")] * 2

    setup(_changed(twice))
    package = (await service.start_close(ALICE, ENTITY, PERIOD, "t1"))["package"]
    reclass = [e for e in package["entries"] if e["source"].startswith("prepaid_reclass")]
    assert [e["source"] for e in reclass] == [
        "prepaid_reclass:2026-11-04:330000",
        "prepaid_reclass:2026-11-04:330000#2",
    ]
    unknown = [f["id"] for f in package["needs_a_person"] if f["kind"] == "unidentified_bank_item"]
    assert unknown == ["unidentified_bank_item:2026-11-29:-50000", "unidentified_bank_item:2026-11-29:-50000#2"]


async def test_a_figure_not_in_the_evidence_is_withheld_even_if_the_verifier_agrees():
    setup(gateway=_LaxVerifier("Software expense rose $9,999.00 [1]."))
    out = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    [commentary] = out["package"]["commentary"]
    assert commentary["grounded"] is False and commentary["text"] == "" and commentary["citations"] == []


async def test_a_figure_the_evidence_holds_passes_the_gate():
    draft = "Software expense was $8,100.00 against $5,000.00, a change of +$3,100.00 (62.0%). [1]"
    setup(gateway=_LaxVerifier(draft))
    [commentary] = (await service.start_close(ALICE, ENTITY, PERIOD, "t1"))["package"]["commentary"]
    assert commentary["grounded"] is True and "62.0%" in commentary["text"]


async def test_a_variance_whose_explanation_was_withheld_is_carried_forward_for_a_person():
    setup(gateway=_LaxVerifier("Software expense rose $9,999.00 [1]."))  # the number gate withholds it
    started = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    package = started["package"]
    assert "variance:6100:2026-11" in [f["id"] for f in package["needs_a_person"]]
    done = await service.decide(CAROL, "t1", [e["id"] for e in package["entries"]])
    assert done["status"] == "closed"
    assert any(s.startswith("Software expense rose") for s in done["report"]["carried_forward"])


async def test_every_ledger_citation_carries_the_sentence_it_stands_for():
    """The live judge (evals/close/judge_variance.py) grades an explanation against its citations' snippets alone."""
    setup()
    package = (await service.start_close(ALICE, ENTITY, PERIOD, "t1"))["package"]
    cited = [c for row in package["commentary"] for c in row["citations"]]
    assert cited and all(c["snippet"] for c in cited)
    ledger = [c for c in cited if c["uri"].startswith("ledger://")]
    assert any("$8,100.00" in c["snippet"] for c in ledger)
