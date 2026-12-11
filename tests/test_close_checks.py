"""Edge cases of the close arithmetic, the recon engine switch, the tool refusals and the policy files."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from uuid import UUID

import pytest
from finance_agents.close import books as bk
from finance_agents.close import checks, recon_engine
from finance_agents.close.ledger import LedgerError, MemoryLedger
from finance_agents.close.policies import PolicyRetriever
from finance_agents.close.tools import close_registry
from finance_agents.config import settings
from finance_agents.contracts import Principal, QueryIntent, RetrievalRequest, ToolCall, UnderstoodQuery
from finance_agents.harness.runner import run_tool

ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance"], roles=["analyst"])
BOB = Principal(user_id="bob", org_id=ORG, org_slug="acme", groups=["engineering"], roles=["viewer"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
ENTITY, PERIOD = "acme-us", "2026-11"
POLICY_DIR = Path(__file__).resolve().parents[1] / "db" / "policies"


# ---------- A: prepaid period boundary ----------
def _license(start: str, end: str) -> list[bk.ExpenseLine]:
    return [
        bk.ExpenseLine(
            account="6100",
            date=date(2026, 11, 4),
            amount_cents=360_000,
            memo="annual license",
            service_start=date.fromisoformat(start),
            service_end=date.fromisoformat(end),
        )
    ]


@pytest.mark.parametrize(
    "start, end, expected",
    [
        ("2026-11-01", "2027-10-31", (12, 11, 330_000)),  # the demo: current month stays, 11 months move
        ("2026-12-01", "2027-11-30", (12, 12, 360_000)),  # starts next month: all of it is prepaid
        ("2027-01-01", "2027-12-31", (12, 12, 360_000)),  # starts later still
        # shortcut: a term starting mid-month is spread over the calendar months it touches (13 for
        # 2026-11-15..2027-11-14), upgrade when a day-aligned rule is chosen
        ("2026-11-15", "2027-11-14", (13, 12, 332_307)),
        ("2026-01-01", "2026-12-31", (12, 1, 30_000)),  # one month left
        ("2026-01-01", "2026-11-30", None),  # ends in the period: nothing falls after it
        ("2025-11-01", "2026-10-31", None),  # wholly in the past
    ],
)
def test_prepaid_boundaries(start, end, expected):
    got = [
        (c.months_total, c.months_after_period, c.reclass_cents)
        for c in checks.prepaid_candidates(_license(start, end), PERIOD)
    ]
    assert got == ([expected] if expected else [])


# ---------- B: flux boundary ----------
def _flux(current: int, prior: int) -> list[checks.Variance]:
    return checks.flux({"6100": current}, {"6100": prior}, {"6100": "Software"})


def test_flux_compares_the_unrounded_percentage():
    # +9.98% of $2,000,000 is $199,600: over the dollar floor, under the percent floor (rounds to 10.0)
    assert _flux(2_000_000 + 199_600, 2_000_000) == []
    flagged = _flux(2_000_000 + 200_000, 2_000_000)  # exactly 10%
    assert [v.change_pct for v in flagged] == [10.0]


def test_flux_zero_prior_month_is_flagged_on_amount_alone():
    assert [(v.change_cents, v.change_pct) for v in _flux(100_000, 0)] == [(100_000, None)]
    assert _flux(99_999, 0) == []


# ---------- C: the bank reconciliation proof ----------
def test_unexplained_is_the_opening_difference():
    """The matched lines cancel, so the proof catches what the lines cannot explain: an opening that differs."""
    bank = [bk.CashLine(date=date(2026, 11, 5), amount_cents=-100_000, ref=None)]
    rec = checks.reconcile_bank(5_000_000, [], 5_100_000, bank)
    assert rec.unexplained_cents == 100_000


# ---------- E: entries and tie-out ----------
def _entry(lines: list[tuple[str, int, int]], period: str = PERIOD) -> checks.JournalEntry:
    return checks.JournalEntry(
        id="x",
        entity=ENTITY,
        period=period,
        memo="m",
        source="s",
        lines=[checks.JournalLine(account=a, debit_cents=d, credit_cents=c) for a, d, c in lines],
    )


def test_entry_problems_names_negative_amounts_and_bad_periods():
    chart = bk.demo_books().chart
    negative = checks.entry_problems(_entry([("6900", -100, 0), ("1000", 0, -100)]), chart)
    assert any("negative amount" in p for p in negative)
    assert any(
        "not YYYY-MM" in p
        for p in checks.entry_problems(_entry([("6900", 100, 0), ("1000", 0, 100)], "2026-13"), chart)
    )
    assert checks.entry_problems(_entry([("6900", 100, 0), ("1000", 0, 100)]), chart) == []


def test_tie_out_leaves_a_gap_the_unposted_invoices_do_not_explain():
    invoices = [
        bk.Invoice(number="A", vendor="v", date=date(2026, 11, 1), amount_cents=500, expense_account="6000"),
        bk.Invoice(
            number="B", vendor="v", date=date(2026, 11, 2), amount_cents=200, expense_account="6000", posted_to_gl=False
        ),
    ]
    tie = checks.tie_out("2000", -450, invoices)  # the ledger owes 450; the subledger 700; B explains 200
    assert (tie.difference_cents, tie.unexplained_cents) == (250, 50)
    assert checks.tie_out("2000", -500, invoices).unexplained_cents == 0


def test_apply_entries_debits_add_and_credits_subtract():
    entry = _entry([("6900", 3_500, 0), ("1000", 0, 3_500)])
    assert checks.apply_entries({"1000": 10_000}, [entry]) == {"1000": 6_500, "6900": 3_500}


# ---------- F: the recon engine switch ----------
def _books() -> bk.Books:
    return bk.demo_books()


async def test_rust_engine_equals_python_through_reconcile(monkeypatch):
    if not recon_engine.recon_bin().exists():
        pytest.skip("recon binary not built (make recon)")
    monkeypatch.chdir("/")  # a relative HR_RECON_BIN must not depend on the caller's directory
    books = _books()
    python = await recon_engine.reconcile(books)
    monkeypatch.setattr(settings, "hr_recon_engine", "rust")
    assert await recon_engine.reconcile(books) == python


async def test_unknown_engine_is_refused(monkeypatch):
    monkeypatch.setattr(settings, "hr_recon_engine", "go")
    with pytest.raises(ValueError, match="unknown HR_RECON_ENGINE"):
        await recon_engine.reconcile(_books())


async def test_missing_binary_says_how_to_build_it(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "hr_recon_engine", "rust")
    monkeypatch.setattr(settings, "hr_recon_bin", str(tmp_path / "nope"))
    with pytest.raises(RuntimeError, match="make recon"):
        await recon_engine.reconcile(_books())


# ---------- H: tools map ledger refusals ----------
_LINES = [
    {"account": "6900", "debit_cents": 100, "credit_cents": 0},
    {"account": "1000", "debit_cents": 0, "credit_cents": 100},
]


def _propose(lines=_LINES) -> ToolCall:
    return ToolCall(
        tool="propose_journal_entry",
        arguments={"entity": ENTITY, "period": PERIOD, "memo": "m", "source": "s", "lines": lines},
    )


class _ConflictLedger(MemoryLedger):
    async def draft(self, principal, actor, entry):
        raise LedgerError("id_conflict", entry.id)


async def test_propose_maps_a_ledger_conflict_to_a_refusal():
    res = await run_tool(ALICE, _propose(), "t", close_registry(ledger=_ConflictLedger()))
    assert (res.ok, res.error) == (False, "id_conflict")


async def test_propose_and_close_refuse_by_ledger_code():
    ledger = MemoryLedger()
    registry = close_registry(ledger=ledger)
    period = {"entity": ENTITY, "period": PERIOD}
    drafted = await run_tool(ALICE, _propose(), "t", registry)
    close = ToolCall(tool="close_period", arguments=period)
    refused = await run_tool(CAROL, close, "t", registry, approved=True)
    assert (refused.ok, refused.error) == (False, "open_drafts")
    post = ToolCall(tool="post_journal_entry", arguments={"entry_id": drafted.output["id"]})
    assert (await run_tool(CAROL, post, "t", registry, approved=True)).ok
    assert (await run_tool(CAROL, close, "t", registry, approved=True)).ok
    late = await run_tool(
        ALICE, _propose([{**_LINES[0], "debit_cents": 300}, {**_LINES[1], "credit_cents": 300}]), "t", registry
    )
    assert (late.ok, late.error) == (False, "period_closed")


# ---------- I, J: one usd, and the policy access list ----------
def test_cli_uses_the_team_usd():
    from finance_agents.close import cli, presentation

    assert cli.usd is presentation.usd


async def test_policy_retriever_returns_nothing_outside_its_readers():
    query = UnderstoodQuery(original="prepaid", rewritten="prepaid expense policy", intent=QueryIntent.lookup)
    for who, found in ((ALICE, True), (CAROL, True), (BOB, False)):
        result = await PolicyRetriever().retrieve(RetrievalRequest(principal=who, query=query))
        assert bool(result.chunks) is found, who.user_id


# ---------- K: the Cedar action groups match the tools' risk ----------
def test_close_tool_risk_matches_its_cedar_action_group():
    schema = (POLICY_DIR / "schema.cedarschema").read_text()
    group = {name: grp for name, grp in re.findall(r'action "tool:(\w+)" in \[(\w+)\]', schema)}
    registry = close_registry(ledger=MemoryLedger())
    for name in registry.names():
        spec = registry.get(name).spec
        if spec.name == "search_documents":
            continue  # any role in its org: no group
        assert (spec.risk.value == "read") == (group[spec.name] == "ReadTools"), spec.name
