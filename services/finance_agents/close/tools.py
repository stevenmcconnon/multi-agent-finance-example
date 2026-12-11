"""The close's tool implementations and `close_registry`. Each one is a thin, typed door onto `checks.py` (arithmetic)
or the ledger (journal). The input and output models are in `tool_contracts.py`.

Rules every tool here follows:
  - a business refusal is a result (`ok=False`, stable `error` code), never an exception: the runner retries
    only transient failures, and a refusal must not be retried;
  - the output has a pydantic model and `spec.output_schema` comes from it, so a caller knows the shape;
  - drafting an entry is a READ-risk tool (a draft moves no balance); posting is the money step.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import BaseModel

from ..contracts import Principal, RiskLevel, ToolCall, ToolResult, ToolSpec
from ..harness.registry import ToolRegistry
from ..harness.tools.search_documents import SearchDocumentsTool
from . import anomaly, checks, recon_engine
from . import books as books_mod
from .books import Books
from .checks import BankRec, JournalEntry, TieOut
from .ledger import Ledger, LedgerError, get_ledger
from .policies import get_policy_retriever
from .tool_contracts import (
    ClosedOutput,
    EntryInput,
    FluxOutput,
    PeriodInput,
    ProposeInput,
    ScoredItem,
    ScoreInput,
    ScoreOutput,
    ScorerOut,
)
from .tool_support import BooksSource, ReadTool, demo_source, ok, refused, spec

_SUGGESTION = "A model's suggestion for where to look first. It changes no entry, figure or status."
_OFF = "no score: attention scoring is switched off (HR_ATTENTION_SCORER=off)"


class BankReconciliationTool(ReadTool):
    spec = spec(
        "bank_reconciliation",
        "Match the books' cash to the bank statement; list timing items, bank-only items and mismatches.",
        PeriodInput,
        BankRec,
        RiskLevel.read,
        ["analyst", "admin"],
    )

    async def _result(self, books: Books) -> BaseModel:
        return await recon_engine.reconcile(books)


class SubledgerTieoutTool(ReadTool):
    spec = spec(
        "subledger_tieout",
        "Tie the payables subledger to the payables control account; list unposted invoices. At a fiscal year-end also "
        "list prepaid items whose service has ended.",
        PeriodInput,
        TieOut,
        RiskLevel.read,
        ["analyst", "admin"],
    )

    async def _result(self, books: Books) -> BaseModel:
        tie = checks.tie_out(books_mod.PAYABLES, books.trial_balance.get(books_mod.PAYABLES, 0), books.payables)
        if checks.is_year_end(books):
            tie = tie.model_copy(
                update={"elapsed_prepaids": checks.elapsed_prepaids(books.prepaid_schedule, books.period)}
            )
        return tie


class FluxAnalysisTool(ReadTool):
    spec = spec(
        "flux_analysis",
        "Flag accounts that moved against the prior month, with their expense lines and prepaid candidates.",
        PeriodInput,
        FluxOutput,
        RiskLevel.read,
        ["analyst", "admin"],
    )

    async def _result(self, books: Books) -> BaseModel:
        variances = checks.flux(books.activity, books.prior_activity, books.chart)
        flagged = {v.account for v in variances}
        return FluxOutput(
            variances=variances,
            detail={a: [x for x in books.expense_detail if x.account == a] for a in sorted(flagged)},
            prepaid_candidates=checks.prepaid_candidates(books.expense_detail, books.period),
        )


class ScoreAnomaliesTool:
    """The attention model as a tool. It calls `anomaly/` and holds none of its logic: a ranking, never a decision."""

    spec = spec(
        "score_anomalies",
        "Rank flagged variances and unflagged expense lines by how unusual a fitted model finds them, with reasons "
        "and the history it was fitted on. A ranking only: it changes no entry, figure or status.",
        ScoreInput,
        ScoreOutput,
        RiskLevel.read,
        ["analyst", "admin"],
    )

    def __init__(self, source: BooksSource) -> None:
        self._source = source

    async def run(self, principal: Principal, call: ToolCall) -> ToolResult:
        inp = ScoreInput(**call.arguments)
        try:
            books = self._source(principal, inp.entity, inp.period)
        except KeyError:
            return refused(self.spec.name, "books_not_found")
        ranker = anomaly.ranker_for(inp.entity, inp.period)
        if ranker is None:
            return ok(self.spec.name, ScoreOutput(label=_SUGGESTION, scorer=None, note=_OFF, items=[]))
        items: list[ScoredItem] = []
        for v in checks.flux(books.activity, books.prior_activity, books.chart):
            detail = [x for x in books.expense_detail if x.account == v.account]
            if a := ranker.variance(v.account, v.current_cents, detail):
                items.append(
                    ScoredItem(kind="variance", account=v.account, date=None, amount_cents=v.current_cents, **a)
                )
        look = ranker.worth_a_look(books.expense_detail, set(), inp.top_n)
        items += [ScoredItem(kind="line", **{**i, **i["attention"]}) for i in look["items"]]
        scorer = ScorerOut(**look["scorer"]) if look["scorer"] else None
        return ok(self.spec.name, ScoreOutput(label=look["label"], scorer=scorer, note=look["note"], items=items))


class ProposeJournalEntryTool:
    # READ risk on purpose: a draft changes no balance (but it is stored, so `stores`). Posting is the money step.
    spec = spec(
        "propose_journal_entry",
        "Record a draft journal entry. The same proposal is always the same entry.",
        ProposeInput,
        JournalEntry,
        RiskLevel.read,
        ["analyst", "admin"],
        stores=True,
    )

    def __init__(self, source: BooksSource, ledger: Ledger) -> None:
        self._source, self._ledger = source, ledger

    async def run(self, principal: Principal, call: ToolCall) -> ToolResult:
        inp = ProposeInput(**call.arguments)
        try:
            books = self._source(principal, inp.entity, inp.period)
        except KeyError:
            return refused(self.spec.name, "books_not_found")
        # The id is a hash of the content, so asking twice cannot draft twice (natural idempotency). Hashed: org slug,
        # entity, period, source, memo, lines; the slug plus every field ledger.py `_same` (and the Go ledger) compares,
        # so a corrected memo is a new draft, not an `id_conflict`.
        body = json.dumps(
            [principal.org_slug, inp.entity, inp.period, inp.source, inp.memo, [x.model_dump() for x in inp.lines]],
            sort_keys=True,
        )
        entry = JournalEntry(
            id="je_" + hashlib.sha256(body.encode()).hexdigest()[:16],
            entity=inp.entity,
            period=inp.period,
            memo=inp.memo,
            source=inp.source,
            lines=inp.lines,
        )
        if problems := checks.entry_problems(entry, books.chart):
            return refused(self.spec.name, f"invalid_entry: {problems[0]}")
        try:
            stored = await self._ledger.draft(principal, "agent:preparer", entry)
        except LedgerError as exc:
            return refused(self.spec.name, exc.code)
        return ok(self.spec.name, stored)


class PostJournalEntryTool:
    spec = ToolSpec(
        name="post_journal_entry",
        description="Post an approved draft entry to the ledger. The preparer cannot post their own entry.",
        input_schema=EntryInput.model_json_schema(),
        output_schema=JournalEntry.model_json_schema(),
        risk=RiskLevel.money,
        required_roles=["admin"],
        idempotent=True,
    )

    def __init__(self, ledger: Ledger) -> None:
        self._ledger = ledger

    async def run(self, principal: Principal, call: ToolCall) -> ToolResult:
        inp = EntryInput(**call.arguments)
        try:
            return ok(self.spec.name, await self._ledger.post(principal, "agent:controller-desk", inp.entry_id))
        except LedgerError as exc:
            return refused(self.spec.name, exc.code)


class ClosePeriodTool:
    spec = spec(
        "close_period",
        "Close the period: no more drafts or postings. Refused while drafts remain, and at a fiscal year-end until the "
        "closing entry is posted.",
        PeriodInput,
        ClosedOutput,
        RiskLevel.write,
        ["admin"],
    )

    def __init__(self, ledger: Ledger, source: BooksSource) -> None:
        self._ledger, self._source = ledger, source

    async def run(self, principal: Principal, call: ToolCall) -> ToolResult:
        inp = PeriodInput(**call.arguments)
        try:
            books = self._source(principal, inp.entity, inp.period)
        except KeyError:
            return refused(self.spec.name, "books_not_found")
        # Who proves what at a year-end close:
        #   this tool    amounts: the books plus EVERY posted entry of the period, closing lines recomputed; any left
        #                refuses (so a wrong closing entry that posted is caught here, close/year_end.py)
        #   the ledger   shape and posting order only: a closing entry touches only income, expense and retained
        #                earnings, and is the latest posting on each account; it never sums a balance
        if checks.is_year_end(books):
            # A fiscal year ends only once its income and expense balances are closed to retained earnings: the closing
            # entry is posted, after the adjusting entries, as its own approval (close/year_end.py).
            # This is the tool's own early refusal: the in-memory and Go ledgers refuse the same close themselves
            # (`year_end_closing_required`), so a ledger reached some other way is held to it too.
            posted = [
                e
                for e in await self._ledger.entries(principal, "agent:controller-desk", inp.entity, inp.period)
                if e.status == "posted"
            ]
            if checks.closing_entry_lines(checks.apply_entries(books.trial_balance, posted)):
                return refused(self.spec.name, "year_end_closing_required")
        try:
            await self._ledger.close_period(principal, "agent:controller-desk", inp.entity, inp.period)
        except LedgerError as exc:
            return refused(self.spec.name, exc.code)
        return ok(self.spec.name, ClosedOutput(entity=inp.entity, period=inp.period, status="closed"))


def close_registry(books: BooksSource = demo_source, ledger: Ledger | None = None) -> ToolRegistry:
    ledger = ledger or get_ledger()
    tools: list[Any] = [
        BankReconciliationTool(books),
        SubledgerTieoutTool(books),
        FluxAnalysisTool(books),
        ScoreAnomaliesTool(books),
        ProposeJournalEntryTool(books, ledger),
        PostJournalEntryTool(ledger),
        ClosePeriodTool(ledger, books),
        SearchDocumentsTool(get_policy_retriever()),
    ]
    return ToolRegistry(tools)
