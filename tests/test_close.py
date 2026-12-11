"""The month-end close: the arithmetic, the tools, and the whole team run offline (no database, no network)."""

from __future__ import annotations

import json
import re
from uuid import UUID

import pytest
from finance_agents.close import books as bk
from finance_agents.close import checks, feedback, graph
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.policies import POLICIES
from finance_agents.close.tools import (
    BankRec,
    ClosedOutput,
    FluxOutput,
    JournalEntry,
    TieOut,
    close_registry,
    demo_source,
)
from finance_agents.contracts import ModelRole, ModelUsage, Principal, ToolCall
from finance_agents.gateway import FakeGateway
from finance_agents.harness.runner import run_tool
from langgraph.checkpoint.memory import MemorySaver

ORG = UUID("00000000-0000-0000-0000-000000000001")
OTHER_ORG = UUID("00000000-0000-0000-0000-000000000002")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
BOB = Principal(user_id="bob", org_id=ORG, org_slug="acme", groups=["engineering"], roles=["viewer"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
ENTITY, PERIOD = "acme-us", "2026-11"
FEE, INVOICE, PREPAID = 3_500, 240_000, 330_000


def setup(source=demo_source, gateway=None, ledger=None) -> MemoryLedger:
    ledger = ledger or MemoryLedger()
    graph.configure(
        gateway=gateway or FakeGateway(),
        registry=close_registry(books=source, ledger=ledger),
        checkpointer=MemorySaver(),
        books=source,
    )
    return ledger


@pytest.fixture(autouse=True)
def reset_graph():
    yield
    graph.configure()


@pytest.fixture
def sink(monkeypatch, tmp_path):
    """Rejections go to a temp file; calling the fixture reads the rows written so far."""
    monkeypatch.setattr(feedback, "FEEDBACK_FILE", tmp_path / "rejections.jsonl")
    return lambda: [json.loads(line) for line in (tmp_path / "rejections.jsonl").read_text().splitlines()]


def amounts(entries: list[dict]) -> list[int]:
    return sorted(e["lines"][0]["debit_cents"] for e in entries)


# ---------- the books and the arithmetic ----------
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


# ---------- the tools ----------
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


# ---------- the whole team ----------
async def test_full_run_closes_the_period():
    ledger = setup()
    started = await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    assert started["status"] == "awaiting_approval"
    package = started["package"]
    assert amounts(package["entries"]) == sorted([FEE, INVOICE, PREPAID])
    assert [f["kind"] for f in package["needs_a_person"]] == ["amount_mismatch"]
    [commentary] = package["commentary"]
    assert commentary["grounded"] and any("FIN-POL-004" in c["title"] for c in commentary["citations"])
    assert any("Ledger detail" in c["title"] for c in commentary["citations"])

    done = await graph.decide(CAROL, "t1", [e["id"] for e in package["entries"]])
    report = done["report"]
    assert done["status"] == "closed" and report["trial_balance_sums_to_zero"]
    assert report["adjusted_trial_balance"]["6100"] == 480_000
    assert report["adjusted_trial_balance"]["1000"] == 6_413_500
    assert {e.status for e in await ledger.entries(CAROL, "t", ENTITY, PERIOD)} == {"posted"}
    assert (await graph.status(CAROL, "t1"))["status"] == "closed"


async def test_separation_of_duties_leaves_the_period_open():
    ledger = setup()
    started = await graph.start_close(CAROL, ENTITY, PERIOD, "t1")
    done = await graph.decide(CAROL, "t1", [e["id"] for e in started["package"]["entries"]])
    assert done["status"] == "open"
    assert {p["error"] for p in done["report"]["posted"]} == {"separation_of_duties"}
    assert {e.status for e in await ledger.entries(CAROL, "t", ENTITY, PERIOD)} == {"draft"}


async def test_rejection_is_recorded_and_the_rest_post(sink):
    ledger = setup()
    started = await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    first, *rest = started["package"]["entries"]
    done = await graph.decide(CAROL, "t1", [e["id"] for e in rest], {first["id"]: "wrong account"})
    assert done["status"] == "open"
    assert [(r["entry_id"], r["note"], r["rejected_by"]) for r in sink()] == [(first["id"], "wrong account", "carol")]
    assert sorted(e.status for e in await ledger.entries(CAROL, "t", ENTITY, PERIOD)) == ["draft", "posted", "posted"]


async def test_viewer_fails_and_drafts_nothing():
    ledger = setup()
    out = await graph.start_close(BOB, ENTITY, PERIOD, "t1")
    assert out["status"] == "failed" and any("forbidden" in e for e in out["report"]["errors"])
    assert await ledger.entries(CAROL, "t", ENTITY, PERIOD) == []


def _changed(change):
    def source(principal, entity, period):
        books = demo_source(principal, entity, period)
        change(books)
        return books

    return source


async def test_a_reconciliation_that_does_not_prove_blocks_the_close():
    ledger = setup(_changed(lambda b: setattr(b, "bank_opening_cents", b.bank_opening_cents + 5_000)))
    out = await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    assert out["status"] == "blocked"
    assert any(f["level"] == "blocker" for f in out["report"]["findings"])
    assert await ledger.entries(CAROL, "t", ENTITY, PERIOD) == []
    with pytest.raises(LookupError):
        await graph.decide(CAROL, "t1", [])


async def test_an_unidentified_bank_credit_is_never_booked():
    wire = bk.CashLine(date="2026-11-29", amount_cents=90_000, memo="Wire in")
    setup(_changed(lambda b: b.bank_lines.append(wire)))
    out = await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    [found] = [f for f in out["package"]["needs_a_person"] if f["kind"] == "unidentified_bank_item"]
    assert found["treatment"] == "human" and found["entry"] is None
    assert amounts(out["package"]["entries"]) == sorted([FEE, INVOICE, PREPAID])


async def test_the_same_close_twice_drafts_the_same_entries_and_posts_once():
    ledger = setup()
    one = await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    two = await graph.start_close(ALICE, ENTITY, PERIOD, "t2")
    ids = [e["id"] for e in one["package"]["entries"]]
    assert ids == [e["id"] for e in two["package"]["entries"]] and len(ledger._entries) == 3
    assert (await graph.decide(CAROL, "t1", ids))["status"] == "closed"
    again = await graph.decide(CAROL, "t2", ids)
    assert again["status"] == "closed" and all(p["ok"] for p in again["report"]["posted"])
    assert {e.approved_by for e in await ledger.entries(CAROL, "t", ENTITY, PERIOD)} == {"carol"}


async def test_an_id_outside_the_package_is_refused_without_calling_the_tool():
    setup()
    await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    done = await graph.decide(CAROL, "t1", ["je_not_in_the_package"])
    assert done["report"]["posted"] == [{"id": "je_not_in_the_package", "ok": False, "error": "not_in_package"}]
    assert done["status"] == "open"


class _MadeUpNumbers(FakeGateway):
    async def complete(self, role, system, messages, **kwargs):
        if role == ModelRole.generate:
            return "Software expense rose $9,999.00.", ModelUsage(model="made-up")
        return await super().complete(role, system, messages, **kwargs)


async def test_the_model_never_supplies_a_number():
    setup(gateway=_MadeUpNumbers())
    out = await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    [commentary] = out["package"]["commentary"]
    assert commentary["grounded"] is False and commentary["text"] == ""
    snap = await graph._graph().aget_state({"configurable": {"thread_id": "t1"}})
    [variance] = [f for f in snap.values["findings"] if f["kind"] == "variance"]
    assert "explanation needed from a person" in variance["summary"] and variance["level"] == "confirm"
    assert amounts(out["package"]["entries"]) == sorted([FEE, INVOICE, PREPAID])


async def test_specialists_run_in_one_superstep():
    setup()
    seen: list[str] = []
    state = {"principal": ALICE.model_dump(mode="json"), "entity": ENTITY, "period": PERIOD, "thread_id": "t1"}
    config = {"configurable": {"thread_id": "t1"}}
    async for update in graph._graph().astream(state, config, stream_mode="updates"):
        seen += [n for n in update if not n.startswith("__")]
    assert set(seen[:3]) == {"bank", "subledger", "flux"} and seen[3] == "prepare"


async def test_another_orgs_approver_is_refused():
    setup()
    await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    stranger = CAROL.model_copy(update={"org_id": OTHER_ORG, "org_slug": "globex"})
    with pytest.raises(PermissionError):
        await graph.decide(stranger, "t1", [])


# ---------- distinct findings for identical lines ----------
async def test_two_identical_same_day_fees_are_two_entries_and_the_report_agrees_with_the_ledger():
    second_fee = bk.CashLine(date="2026-11-30", amount_cents=-FEE, memo="Monthly service fee")
    ledger = setup(_changed(lambda b: b.bank_lines.append(second_fee)))
    started = await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    package = started["package"]
    fees = [e for e in package["entries"] if e["lines"][0]["account"] == bk.BANK_FEES]
    assert [e["source"] for e in fees] == ["bank_fee:2026-11-30:-3500", "bank_fee:2026-11-30:-3500#2"]
    assert len({e["id"] for e in fees}) == 2 and package["review"]["entries_checked"] == 4
    done = await graph.decide(CAROL, "t1", [e["id"] for e in package["entries"]])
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
    package = (await graph.start_close(ALICE, ENTITY, PERIOD, "t1"))["package"]
    reclass = [e for e in package["entries"] if e["source"].startswith("prepaid_reclass")]
    assert [e["source"] for e in reclass] == [
        "prepaid_reclass:2026-11-04:330000",
        "prepaid_reclass:2026-11-04:330000#2",
    ]
    unknown = [f["id"] for f in package["needs_a_person"] if f["kind"] == "unidentified_bank_item"]
    assert unknown == ["unidentified_bank_item:2026-11-29:-50000", "unidentified_bank_item:2026-11-29:-50000#2"]


# ---------- the number gate ----------
class _LaxVerifier(FakeGateway):
    """A model that writes a figure the evidence does not hold, and a verifier that waves it through."""

    def __init__(self, draft: str) -> None:
        super().__init__()
        self.draft, self.evidence = draft, []

    async def complete(self, role, system, messages, **kwargs):
        if role == ModelRole.generate:
            self.evidence.append(messages[0]["content"])
            return self.draft, ModelUsage(model="made-up")
        if role == ModelRole.verify:
            return '{"grounded": true, "confidence": 0.99, "unsupported_claims": []}', ModelUsage(model="lax")
        return await super().complete(role, system, messages, **kwargs)


async def test_a_figure_not_in_the_evidence_is_withheld_even_if_the_verifier_agrees():
    setup(gateway=_LaxVerifier("Software expense rose $9,999.00 [1]."))
    out = await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    [commentary] = out["package"]["commentary"]
    assert commentary["grounded"] is False and commentary["text"] == "" and commentary["citations"] == []


async def test_a_figure_the_evidence_holds_passes_the_gate():
    draft = "Software expense was $8,100.00 against $5,000.00, a change of +$3,100.00 (62.0%). [1]"
    setup(gateway=_LaxVerifier(draft))
    [commentary] = (await graph.start_close(ALICE, ENTITY, PERIOD, "t1"))["package"]["commentary"]
    assert commentary["grounded"] is True and "62.0%" in commentary["text"]


async def test_ledger_cash_that_disagrees_with_the_books_cash_list_blocks_the_close():
    def move_cash_and_equity(b):
        b.trial_balance[bk.CASH] += 10_000_000  # the trial balance still sums to zero
        b.trial_balance["3000"] -= 10_000_000

    setup(_changed(move_cash_and_equity))
    out = await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    assert out["status"] == "blocked"
    [found] = [f for f in out["report"]["findings"] if f["kind"] == "cash_does_not_tie_to_ledger"]
    assert (found["level"], found["treatment"], found["amount_cents"]) == ("blocker", "human", 10_000_000)
    with pytest.raises(LookupError):
        await graph.decide(CAROL, "t1", [])


async def test_a_credit_balance_account_reads_by_size_not_sign():
    def revenue_up(b):
        b.activity["4000"], b.prior_activity["4000"] = -3_500_000, -2_850_000  # credits: more negative = more revenue

    # The writer quotes the computed sentence, so the number gate passes only if the evidence says exactly this.
    quote = (
        "Revenue was $35,000.00 in 2026-11 against $28,500.00 in the prior month, a change of +$6,500.00 (22.8%). [1]"
    )
    gateway = _LaxVerifier(quote)
    setup(_changed(revenue_up), gateway=gateway)
    package = (await graph.start_close(ALICE, ENTITY, PERIOD, "t1"))["package"]
    snap = await graph._graph().aget_state({"configurable": {"thread_id": "t1"}})
    [variance] = [f for f in snap.values["findings"] if f["id"].startswith("variance:4000")]
    assert variance["summary"].startswith("Revenue rose $6,500.00 (22.8%) from the prior month")
    assert {c["account"]: c["grounded"] for c in package["commentary"]} == {"4000": True, "6100": False}
    [prompt] = [p for p in gateway.evidence if "Revenue was" in p]
    assert "$35,000.00 in 2026-11 against $28,500.00" in prompt and "-$" not in prompt


async def test_a_deposit_mismatch_is_worded_as_money_in():
    def short_deposit(b):
        next(x for x in b.bank_lines if x.ref == "DEP-101").amount_cents = 1_020_000

    setup(_changed(short_deposit))
    package = (await graph.start_close(ALICE, ENTITY, PERIOD, "t1"))["package"]
    [found] = [f for f in package["needs_a_person"] if f["id"] == "amount_mismatch:DEP-101"]
    assert found["summary"].startswith(
        "DEP-101 is recorded at $12,000.00 but the bank cleared $10,200.00, a difference of $1,800.00;"
    )


async def test_starting_a_thread_twice_returns_the_same_run():
    ledger = setup()
    one = await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    two = await graph.start_close(ALICE, ENTITY, PERIOD, "t1")  # a retried Temporal activity does exactly this
    assert two == one
    snap = await graph._graph().aget_state({"configurable": {"thread_id": "t1"}})
    assert len(snap.values["entries"]) == 3 and len(snap.values["findings"]) == 7
    ids = [e["id"] for e in one["package"]["entries"]]
    done = await graph.decide(CAROL, "t1", ids)
    again = await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    assert done["status"] == again["status"] == "closed" and again["report"] == done["report"]
    assert {e.status for e in await ledger.entries(CAROL, "t", ENTITY, PERIOD)} == {"posted"}


async def test_a_refused_start_does_not_hold_the_period_for_the_next_caller():
    ledger = setup()
    assert (await graph.start_close(BOB, ENTITY, PERIOD, "t1"))["status"] == "failed"  # bob may not read finance
    out = await graph.start_close(ALICE, ENTITY, PERIOD, "t1")  # the same thread id: one close per org+entity+period
    assert out["status"] == "awaiting_approval" and len(out["package"]["entries"]) == 3
    snap = await graph._graph().aget_state({"configurable": {"thread_id": "t1"}})
    assert len(snap.values["findings"]) == 7 and not snap.values["errors"]  # reducers did not carry bob's run over
    assert snap.values["principal"]["user_id"] == "alice"
    done = await graph.decide(CAROL, "t1", [e["id"] for e in out["package"]["entries"]])
    assert done["status"] == "closed"
    assert {e.status for e in await ledger.entries(CAROL, "t", ENTITY, PERIOD)} == {"posted"}
    assert (await graph.start_close(BOB, ENTITY, PERIOD, "t1"))["status"] == "closed"  # a closed run is never replaced


async def test_another_org_can_neither_read_nor_restart_a_thread():
    setup()
    await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    stranger = CAROL.model_copy(update={"org_id": OTHER_ORG, "org_slug": "globex"})
    with pytest.raises(PermissionError):
        await graph.status(stranger, "t1")
    with pytest.raises(PermissionError):
        await graph.start_close(stranger, ENTITY, PERIOD, "t1")


async def test_a_variance_whose_explanation_was_withheld_is_carried_forward_for_a_person():
    setup(gateway=_LaxVerifier("Software expense rose $9,999.00 [1]."))  # the number gate withholds it
    started = await graph.start_close(ALICE, ENTITY, PERIOD, "t1")
    package = started["package"]
    assert "variance:6100:2026-11" in [f["id"] for f in package["needs_a_person"]]
    done = await graph.decide(CAROL, "t1", [e["id"] for e in package["entries"]])
    assert done["status"] == "closed"
    assert any(s.startswith("Software expense rose") for s in done["report"]["carried_forward"])
