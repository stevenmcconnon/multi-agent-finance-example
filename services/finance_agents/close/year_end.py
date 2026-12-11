"""The year-end closing entry: the one step a December close has that a November close does not.

At a fiscal year-end the income and expense accounts are closed to retained earnings. That entry is the largest of the
year and its effect cannot be undone, so it is a SECOND approval, after the adjusting entries are posted:

  run 1  the ordinary close of the period. It drafts the adjusting entries (and, at a year-end, an entry for each
         prepaid whose service has ended). `YearEnd.propose` finds drafts and holds the closing entry. The controller
         approves, the adjusting entries post, and `close_period` is refused (`year_end_closing_required`): the
         year is not closed until its income and expense balances are.
  run 2  the same period, a new thread. Every adjusting entry comes back already posted (an entry's id is a hash of its
         content), so none is left to draft: they are carried as `posted_earlier`, calculation history the controller
         sees and never approves again. `YearEnd.propose` computes the closing entry from the trial balance after them,
         drafts it, and the controller approves it as its own package. Then `close_period` is allowed.

  step     package `entries` (decided)  `posted_earlier` (read-only)  ledger after the step: entry status, period
  run 1    the adjusting drafts         none                          adjusting entries: draft; period open
  approve                                                             adjusting: draft -> posted; `close_period`
                                                                      refused (year_end_closing_required): open
  run 2    the closing entry only       the adjusting entries         adjusting: posted, unchanged (proposing them
                                        from run 1                    again returns them posted); closing: draft
  approve                                                             closing: draft -> posted; `close_period`
                                                                      allowed: the period and the year are closed

A month with no adjusting entry (clean books) skips run 1: its first run proposes the closing entry. Each decision must
answer every entry of its package (close/service.py `decision_problem`); a package with no entries is confirmed with
an empty decision.

The preparer still cannot approve it (the ledger refuses), and the model writes none of it: the lines come from
`checks.closing_entry_lines`. Nothing here runs in a month that is not the fiscal year-end.

Worked example (tests/test_close_year_end_workflow.py,
`test_closing_amount_includes_the_unposted_invoice_only_after_it_posts`).
December's books are static and lack an invoice INV-881 for $2,400.00 from a vendor (expense account 6200, $1,500.00
already booked in the static books). Run 1: the checks find the invoice, the Preparer drafts one entry for it, the
controller approves it, the ledger posts it. Run 2: the static books still lack the invoice, so the checks find it
again and the Preparer proposes the same entry; its id is a hash of its content, so the ledger returns it already
posted and it goes to `posted_earlier`. The closing entry is computed from the books plus that entry (account 6200 is
$3,900.00, not $1,500.00) and the entry is shown to the controller and never approved twice.
Not rediscovered: run 2's checks may not find a run-1 entry again, because the source list changed between the runs.
`YearEnd` does not notice; the close-period tool does (close/tools.py `ClosePeriodTool`: it applies EVERY posted entry
of the period to the books and recomputes the closing lines).
  changed proposal  the invoice now reads $2,500.00: run 2 drafts a new adjusting entry (new content, new id) beside
                    the posted one and holds the closing entry. Approved, both post and 6200 counts the invoice twice;
                    the next run's closing entry is built from the books plus the new one only, posts, and
                    `close_period` is refused (`year_end_closing_required`). Rejected, it stays a draft and
                    `close_period` is refused while a draft exists. The period stays open either way.
  removed proposal  the invoice is gone: run 2 has no `posted_earlier`, drafts the closing entry from the static books
                    (6200 at $1,500.00), and the controller's approval POSTS that wrong entry. `close_period` then finds
                    6200 still holding $2,400.00 and is refused (`year_end_closing_required`): the report says `open`,
                    reason `close_period: year_end_closing_required`; the period stays open, and a later run finds the
                    closing entry already posted and is refused again. The report's adjusted trial balance covers only
                    this run's entries, so it shows the income statement cleared: only the reason shows the refusal.
  (pinned by tests/test_close_year_end_workflow.py
  `test_a_posted_adjustment_run_two_does_not_rediscover_leaves_the_year_open`; the changed case was run by hand.)

In production: a wrong posted entry is corrected by a reversing entry through the ledger, and the closing entry is
    recomputed from the ledger's own trial balance.
In this demo: nothing corrects or reverses the wrong entry automatically, and the period stays open until a person
    fixes the ledger, because the demo ledgers have no reversal or void door.
shortcut: no reversal of a wrong posted closing entry, upgrade when the ledger gets a reversal door.

In production: the accounting system's trial balance already includes posted entries, so run 2 reads it directly.
In this demo: the books are the period's UNADJUSTED trial balance and the entries come back from the ledger, so the
balance after adjusting is the books plus the posted entries this run re-proposed, because the books are static.
Upgrade path: read the ledger's posted entries for the period (`Ledger.entries`) when the books are live.
"""

from __future__ import annotations

from typing import Any, ClassVar

from ..harness.registry import ToolRegistry
from . import checks
from .agents.plumbing import _args, _call, _principal
from .checks import JournalEntry
from .presentation import Finding, Kind, _entry_dict, usd
from .tools import BooksSource

CLOSING = "year_end_closing"  # the finding kind, and the prefix of the entry's `source`


class YearEnd:
    name: ClassVar[str] = "YearEnd"
    kind: ClassVar[Kind] = "deterministic"

    def __init__(self, registry: ToolRegistry, books: BooksSource) -> None:
        self.registry, self.books = registry, books

    async def propose(self, state: dict[str, Any]) -> dict[str, Any]:
        """Draft the closing entry when it may be proposed; otherwise say why not in the package's `review`."""
        if state.get("errors"):
            return {}  # a failed read: the graph reports it, and the books may not exist
        principal = _principal(state)
        books = self.books(principal, state["entity"], state["period"])
        if not checks.is_year_end(books):
            return {}
        review = dict(state.get("review", {}))

        def note(status: str, why: str) -> dict[str, Any]:
            return {"review": {**review, "year_end": {"closing_entry": status, "why": why}}}

        if any(f["level"] == "blocker" for f in state.get("findings", [])):
            return {}  # the graph reports it; no closing entry is proposed with a blocker open
        if drafts := state.get("entries", []):  # the Preparer files entries posted earlier under `posted_earlier`
            return note(
                "held", f"adjusting entries still drafts: {len(drafts)}; post them, then close the period again"
            )
        earlier = state.get("posted_earlier", [])
        adjusted = checks.apply_entries(books.trial_balance, [JournalEntry(**e) for e in earlier])
        lines = checks.closing_entry_lines(adjusted)
        if not lines:
            return note("none", "no income or expense balance is left to close")
        source = f"{CLOSING}:{state['period']}"
        closing = JournalEntry(
            id="proposed", entity=state["entity"], period=state["period"], memo="", source=source, lines=lines
        )
        if left := checks.income_statement_balances(checks.apply_entries(adjusted, [closing])):
            return {
                "findings": [
                    Finding(
                        id=f"{CLOSING}_incomplete:{state['period']}",
                        kind=f"{CLOSING}_incomplete",
                        treatment="human",
                        level="blocker",
                        amount_cents=sum(abs(b) for b in left.values()),
                        summary=f"After the closing entry {len(left)} income or expense accounts still hold a balance.",
                        evidence={"source": "reviewer", "accounts": left},
                    ).model_dump(mode="json")
                ]
            }
        # Counted directly: a break-even year has no retained-earnings line, so len(lines) - 1 would miss an account.
        balances = checks.income_statement_balances(adjusted)
        net = sum(balances.values())  # signed: a credit (profit) is negative
        result = (
            f"{usd(abs(net))} {'profit' if net < 0 else 'loss'} goes to retained earnings"
            if net
            else "the year is break-even, so nothing goes to retained earnings"
        )
        memo = f"Close {state['period'][:4]} income and expense accounts to retained earnings"
        body = _entry_dict(memo, source, lines)
        finding = Finding(
            id=source,
            kind=CLOSING,
            treatment="entry",
            level="confirm",
            amount_cents=sum(x.debit_cents for x in lines),
            summary=f"Close the year: {len(balances)} income and expense accounts are cleared and {result}.",
            evidence={"source": "general_ledger_year_to_date", "net_result_cents": net, "accounts": len(balances)},
            entry=body,
        )
        res = await _call(self.registry, principal, state, "propose_journal_entry", {**_args(state), **body})
        if not res.ok:
            finding = finding.model_copy(
                update={
                    "id": f"entry_refused:{source}",
                    "kind": "entry_refused",
                    "treatment": "human",
                    "summary": f"The year-end closing entry was refused ({res.error}); a person must handle it.",
                    "entry": None,
                }
            )
            return {"findings": [finding.model_dump(mode="json")]}
        # Posted by an earlier run whose close_period then failed: history, nothing left to decide.
        if res.output["status"] == "posted":
            return {"posted_earlier": [*earlier, res.output], **note("posted", "the closing entry is already posted")}
        return {
            "findings": [finding.model_dump(mode="json")],
            "entries": [res.output],
            **note(
                "proposed", "the adjusting entries are posted; this entry closes the year and needs its own approval"
            ),
        }
