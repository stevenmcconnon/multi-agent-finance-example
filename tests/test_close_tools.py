"""Close books, checks and tools: the arithmetic, tool schemas and refusals, and the reconciliation blocks."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

import re

import pytest
from close_helpers import (
    ALICE,
    CAROL,
    ENTITY,
    FEE,
    INVOICE,
    PERIOD,
    PREPAID,
    _changed,
    _LaxVerifier,
    amounts,
    reset_graph,
    setup,
)
from finance_agents.close import books as bk
from finance_agents.close import checks, graph, service
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.policies import POLICIES
from finance_agents.close.tools import (
    BankRec,
    ClosedOutput,
    FluxOutput,
    JournalEntry,
    TieOut,
    close_registry,
)
from finance_agents.contracts import ToolCall
from finance_agents.harness.runner import run_tool


def test_demo_books_and_checks():
    b = bk.demo_books()
    assert sum(b.trial_balance.values()) == 0
    rec = checks.reconcile_bank(b.book_opening_cents, b.book_cash, b.bank_opening_cents, b.bank_lines)
    assert rec.unexplained_cents == 0
    assert (len(rec.outstanding_checks), len(rec.deposits_in_transit), len(rec.bank_only), len(rec.mismatches)) == (
        1,
        1,
        1,
        1,
    )
    tie = checks.tie_out(bk.PAYABLES, b.trial_balance[bk.PAYABLES], b.payables)
    assert tie.unexplained_cents == 0 and [i.number for i in tie.unposted] == ["INV-881"]
    assert [v.account for v in checks.flux(b.activity, b.prior_activity, b.chart)] == ["6100"]
    assert [c.reclass_cents for c in checks.prepaid_candidates(b.expense_detail, b.period)] == [PREPAID]


def test_policy_text_and_code_thresholds_agree():
    def dollars(text: str) -> list[int]:
        return [int(m.replace(",", "").replace(".", "")) for m in re.findall(r"\$([\d,]+\.\d\d)", text)]

    flux, prepaid = POLICIES["FIN-POL-007"][1], POLICIES["FIN-POL-004"][1]
    assert dollars(flux) == [checks.FLUX_MIN_CENTS]
    assert float(re.search(r"(\d+)%", flux).group(1)) == checks.FLUX_MIN_PCT
    assert dollars(prepaid) == [checks.PREPAID_MIN_CENTS]


def _entry(lines: list[checks.JournalLine]) -> checks.JournalEntry:
    return checks.JournalEntry(id="x", entity=ENTITY, period=PERIOD, memo="m", source="s", lines=lines)


@pytest.mark.parametrize(
    "lines, expected",
    [
        ([("6900", 100, 0), ("1000", 0, 90)], "do not equal"),
        ([("6900", 100, 0)], "at least two lines"),
        ([("6900", 100, 0), ("9999", 0, 100)], "not in the chart"),
        ([("6900", 100, 100), ("1000", 0, 0)], "exactly one of debit and credit"),
    ],
)
def test_entry_problems(lines, expected):
    entry = _entry([checks.JournalLine(account=a, debit_cents=d, credit_cents=c) for a, d, c in lines])
    assert any(expected in p for p in checks.entry_problems(entry, bk.demo_books().chart))


async def test_tool_outputs_match_their_schemas():
    registry = close_registry(ledger=MemoryLedger())
    args = {"entity": ENTITY, "period": PERIOD}
    entry = {
        **args,
        "memo": "m",
        "source": "s",
        "lines": [
            {"account": "6900", "debit_cents": 100, "credit_cents": 0},
            {"account": "1000", "debit_cents": 0, "credit_cents": 100},
        ],
    }
    cases = [
        ("bank_reconciliation", args, BankRec, CAROL),
        ("subledger_tieout", args, TieOut, ALICE),
        ("flux_analysis", args, FluxOutput, ALICE),
        ("propose_journal_entry", entry, JournalEntry, ALICE),
    ]
    for name, arguments, model, who in cases:
        res = await run_tool(who, ToolCall(tool=name, arguments=arguments), "t", registry)
        assert res.ok, (name, res.error)
        model.model_validate(res.output)
        assert registry.get(name).spec.output_schema == model.model_json_schema()
    drafted = (await run_tool(ALICE, ToolCall(tool="propose_journal_entry", arguments=entry), "t", registry)).output
    posted = await run_tool(
        CAROL, ToolCall(tool="post_journal_entry", arguments={"entry_id": drafted["id"]}), "t", registry, approved=True
    )
    JournalEntry.model_validate(posted.output)
    closed = await run_tool(CAROL, ToolCall(tool="close_period", arguments=args), "t", registry, approved=True)
    ClosedOutput.model_validate(closed.output)
    assert registry.get("close_period").spec.output_schema == ClosedOutput.model_json_schema()


async def test_tool_refusals_are_results_not_exceptions():
    registry = close_registry(ledger=MemoryLedger())
    other = ALICE.model_copy(update={"org_slug": "globex"})
    res = await run_tool(
        other, ToolCall(tool="flux_analysis", arguments={"entity": ENTITY, "period": PERIOD}), "t", registry
    )
    assert (res.ok, res.error) == (False, "books_not_found")
    lines = [
        {"account": "6900", "debit_cents": 100, "credit_cents": 0},
        {"account": "1000", "debit_cents": 0, "credit_cents": 90},
    ]
    call = ToolCall(
        tool="propose_journal_entry",
        arguments={"entity": ENTITY, "period": PERIOD, "memo": "m", "source": "s", "lines": lines},
    )
    res = await run_tool(ALICE, call, "t", registry)
    assert not res.ok and res.error.startswith("invalid_entry: debits")


async def test_a_reconciliation_that_does_not_prove_blocks_the_close():
    ledger = setup(_changed(lambda b: setattr(b, "bank_opening_cents", b.bank_opening_cents + 5_000)))
    out = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    assert out["status"] == "blocked"
    assert any(f["level"] == "blocker" for f in out["report"]["findings"])
    assert await ledger.entries(CAROL, "t", ENTITY, PERIOD) == []
    with pytest.raises(LookupError):
        await service.decide(CAROL, "t1", [])


async def test_an_unidentified_bank_credit_is_never_booked():
    wire = bk.CashLine(date="2026-11-29", amount_cents=90_000, memo="Wire in")
    setup(_changed(lambda b: b.bank_lines.append(wire)))
    out = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    [found] = [f for f in out["package"]["needs_a_person"] if f["kind"] == "unidentified_bank_item"]
    assert found["treatment"] == "human" and found["entry"] is None
    assert amounts(out["package"]["entries"]) == sorted([FEE, INVOICE, PREPAID])


async def test_ledger_cash_that_disagrees_with_the_books_cash_list_blocks_the_close():
    def move_cash_and_equity(b):
        b.trial_balance[bk.CASH] += 10_000_000  # the trial balance still sums to zero
        b.trial_balance["3000"] -= 10_000_000

    setup(_changed(move_cash_and_equity))
    out = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    assert out["status"] == "blocked"
    [found] = [f for f in out["report"]["findings"] if f["kind"] == "cash_does_not_tie_to_ledger"]
    assert (found["level"], found["treatment"], found["amount_cents"]) == ("blocker", "human", 10_000_000)
    with pytest.raises(LookupError):
        await service.decide(CAROL, "t1", [])


async def test_a_credit_balance_account_reads_by_size_not_sign():
    def revenue_up(b):
        b.activity["4000"], b.prior_activity["4000"] = -3_500_000, -2_850_000  # credits: more negative = more revenue

    # The writer quotes the computed sentence, so the number gate passes only if the evidence says exactly this.
    quote = (
        "Revenue was $35,000.00 in 2026-11 against $28,500.00 in the prior month, a change of +$6,500.00 (22.8%). [1]"
    )
    gateway = _LaxVerifier(quote)
    setup(_changed(revenue_up), gateway=gateway)
    package = (await service.start_close(ALICE, ENTITY, PERIOD, "t1"))["package"]
    snap = await graph._graph().aget_state(service._config("t1"))
    [variance] = [f for f in snap.values["findings"] if f["id"].startswith("variance:4000")]
    assert variance["summary"].startswith("Revenue rose $6,500.00 (22.8%) from the prior month")
    assert {c["account"]: c["grounded"] for c in package["commentary"]} == {"4000": True, "6100": False}
    [prompt] = [p for p in gateway.evidence if "Revenue was" in p]
    assert "$35,000.00 in 2026-11 against $28,500.00" in prompt and "-$" not in prompt


async def test_a_deposit_mismatch_is_worded_as_money_in():
    def short_deposit(b):
        next(x for x in b.bank_lines if x.ref == "DEP-101").amount_cents = 1_020_000

    setup(_changed(short_deposit))
    package = (await service.start_close(ALICE, ENTITY, PERIOD, "t1"))["package"]
    [found] = [f for f in package["needs_a_person"] if f["id"] == "amount_mismatch:DEP-101"]
    assert found["summary"].startswith(
        "DEP-101 is recorded at $12,000.00 but the bank cleared $10,200.00, a difference of $1,800.00;"
    )
