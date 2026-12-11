"""Reviewer (deterministic): checks the books after the drafts and lists a few unflagged lines worth a look
(graph node `review`).

It owns the trial-balance and ledger-cash checks and the post-draft variance list. It deliberately re-checks no
single entry (`propose_journal_entry` already did) and never imports the model gateway.
"""

from __future__ import annotations

from datetime import date
from typing import Any, ClassVar

from .. import anomaly, checks
from .. import books as bk
from ..checks import JournalEntry
from ..presentation import Finding, Kind, usd
from ..tools import BooksSource
from .plumbing import _principal


class Reviewer:
    name: ClassVar[str] = "Reviewer"
    kind: ClassVar[Kind] = "deterministic"

    def __init__(self, books: BooksSource) -> None:
        self.books = books

    def check(self, state: dict[str, Any]) -> dict[str, Any]:
        """The books after the drafts. The drafts themselves were already checked by `propose_journal_entry`, which runs
        `entry_problems` on the same chart, so a second per-entry check here could never fail."""
        books = self.books(_principal(state), state["entity"], state["period"])
        drafted = [JournalEntry(**e) for e in state.get("entries", [])]
        earlier = [JournalEntry(**e) for e in state.get("posted_earlier", [])]  # the static books do not hold them
        findings: list[dict[str, Any]] = []
        adjusted = checks.apply_entries(books.trial_balance, [*earlier, *drafted])
        balanced = sum(adjusted.values()) == 0
        if not balanced:
            findings.append(
                Finding(
                    id="trial_balance_out_of_balance",
                    kind="trial_balance_out_of_balance",
                    treatment="human",
                    level="blocker",
                    amount_cents=sum(adjusted.values()),
                    summary=f"The trial balance is out by {usd(sum(adjusted.values()))} after the entries.",
                    evidence={"source": "reviewer"},
                ).model_dump(mode="json")
            )
        ledger_cash = books.trial_balance.get(bk.CASH, 0)
        book_cash = books.book_opening_cents + sum(x.amount_cents for x in books.book_cash)
        if ledger_cash != book_cash:  # the bank rec proves the cash list; this ties that list to the ledger
            findings.append(
                Finding(
                    id="cash_does_not_tie_to_ledger",
                    kind="cash_does_not_tie_to_ledger",
                    treatment="human",
                    level="blocker",
                    amount_cents=ledger_cash - book_cash,
                    summary=f"Ledger cash is {usd(ledger_cash)} but the books' cash lines come to {usd(book_cash)}; "
                    "the reconciliation does not tie to the ledger.",
                    evidence={"source": "reviewer", "ledger_cents": ledger_cash, "book_cents": book_cash},
                ).model_dump(mode="json")
            )
        activity = dict(books.activity)
        for entry in [*earlier, *drafted]:
            for line in entry.lines:
                if line.account in activity:  # only income-statement accounts move the month's activity
                    activity[line.account] += line.debit_cents - line.credit_cents
        remaining = checks.flux(activity, books.prior_activity, books.chart)
        review = {
            "entries_checked": len(drafted),
            "trial_balance_sums_to_zero": balanced,
            "remaining_variances": [v.model_dump(mode="json") for v in remaining],
        }
        if ranker := anomaly.ranker_for(state["entity"], state["period"]):  # absent when switched off
            reclassed = {  # lines already shown as a finding are not "unflagged"
                (
                    f["evidence"]["line"]["account"],
                    date.fromisoformat(f["evidence"]["line"]["date"]),
                    f["evidence"]["line"]["amount_cents"],
                )
                for f in state["findings"]
                if f["kind"] == "prepaid_reclass"
            }
            review["worth_a_look"] = ranker.worth_a_look(books.expense_detail, reclassed)
        return {
            "findings": findings,
            "review": review,
        }
