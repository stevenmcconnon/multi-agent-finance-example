"""The arithmetic of a close. Pure functions over `books`: no model, no IO, no clock.

The rule for what lives here: would two careful accountants get the same answer? Then it is code. A model
never produces, rounds or adjusts a number in this package; it writes sentences about numbers computed here.

`reconcile_bank` is the reference for the Rust port in services/recon-rs (same JSON in, same JSON out;
tests/test_recon_parity.py holds the two together).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel

from .books import PERIOD_PATTERN, RETAINED_EARNINGS, Books, CashLine, ExpenseLine, Invoice, PrepaidItem, account_type

# Mirrors of the written policies (close/policies.py). The policy text is what a person reads and what the
# commentary cites; these are the same thresholds as numbers, pinned together by tests/test_close_tools.py.
FLUX_MIN_CENTS = 100_000  # FIN-POL-007: explain a movement of $1,000.00 or more ...
FLUX_MIN_PCT = 10.0  # ... that is also 10% or more of the prior month
PREPAID_MIN_CENTS = 100_000  # FIN-POL-004: a payment of $1,000.00 or more covering more than one month


# ---------- bank reconciliation ----------
class Mismatch(BaseModel):
    """One reference present on both sides at different amounts."""

    ref: str
    book_cents: int
    bank_cents: int


class BankRec(BaseModel):
    matched: int
    outstanding_checks: list[CashLine]  # in the books, not yet at the bank: money out
    deposits_in_transit: list[CashLine]  # in the books, not yet at the bank: money in
    bank_only: list[CashLine]  # at the bank, not in the books (fees, interest)
    mismatches: list[Mismatch]
    book_balance_cents: int
    bank_balance_cents: int
    adjusted_book_cents: int
    adjusted_bank_cents: int
    unexplained_cents: int  # zero when the reconciliation proves


def reconcile_bank(
    book_opening_cents: int, book: list[CashLine], bank_opening_cents: int, bank: list[CashLine]
) -> BankRec:
    """Match the books to the statement by reference, then by exact amount for lines with no reference.

    1. A book line and a bank line with the same reference pair up: equal amounts are matched, different
       amounts are a mismatch (a transposed digit, a short payment). References are unique per side;
       a repeated reference is left unpaired on purpose so a person sees it.
    2. Lines still unpaired match on exact amount, each book line to the earliest unpaired bank line
       dated on or after it (a bank clears a payment after it is written, never before).
    3. What is left: book-only money out is an outstanding check, book-only money in is a deposit in
       transit, bank-only lines are items the books have not recorded.

    Proof: the adjusted bank balance minus the adjusted book balance. Every matched line sits on both sides
    and every unmatched or mismatched one is added to the side that lacks it, so the lines cancel and
    `unexplained_cents` is always bank opening - book opening: it proves the month's lines are all accounted
    for only when the two statements opened at the same balance, and flags an opening that disagrees.
    """
    # shortcut: the books carry no prior-month outstanding items, so a check written last month that clears
    # this month blocks the close, upgrade when a second period is run
    book_left = sorted(range(len(book)), key=lambda i: (book[i].date, i))
    bank_left = sorted(range(len(bank)), key=lambda i: (bank[i].date, i))
    matched = 0
    mismatches: list[Mismatch] = []

    def unique_refs(lines: list[CashLine], idx: list[int]) -> dict[str, int]:
        seen: dict[str, list[int]] = {}
        for i in idx:
            if lines[i].ref:
                seen.setdefault(lines[i].ref or "", []).append(i)
        return {ref: ids[0] for ref, ids in seen.items() if len(ids) == 1}

    book_refs, bank_refs = unique_refs(book, book_left), unique_refs(bank, bank_left)
    for ref in sorted(book_refs.keys() & bank_refs.keys()):
        b, k = book_refs[ref], bank_refs[ref]
        if book[b].amount_cents == bank[k].amount_cents:
            matched += 1
        else:
            mismatches.append(Mismatch(ref=ref, book_cents=book[b].amount_cents, bank_cents=bank[k].amount_cents))
        book_left.remove(b)
        bank_left.remove(k)

    for b in list(book_left):
        hit = next(
            (k for k in bank_left if bank[k].amount_cents == book[b].amount_cents and bank[k].date >= book[b].date),
            None,
        )
        if hit is not None:
            matched += 1
            book_left.remove(b)
            bank_left.remove(hit)

    outstanding = [book[i] for i in book_left if book[i].amount_cents < 0]
    in_transit = [book[i] for i in book_left if book[i].amount_cents >= 0]
    bank_only = [bank[i] for i in bank_left]
    book_balance = book_opening_cents + sum(line.amount_cents for line in book)
    bank_balance = bank_opening_cents + sum(line.amount_cents for line in bank)
    # Signed amounts: adding them adds the deposits in transit and takes off the outstanding checks.
    adjusted_bank = bank_balance + sum(line.amount_cents for line in outstanding + in_transit)
    adjusted_book = (
        book_balance
        + sum(line.amount_cents for line in bank_only)
        + sum(m.bank_cents - m.book_cents for m in mismatches)
    )
    return BankRec(
        matched=matched,
        outstanding_checks=outstanding,
        deposits_in_transit=in_transit,
        bank_only=bank_only,
        mismatches=mismatches,
        book_balance_cents=book_balance,
        bank_balance_cents=bank_balance,
        adjusted_book_cents=adjusted_book,
        adjusted_bank_cents=adjusted_bank,
        unexplained_cents=adjusted_bank - adjusted_book,
    )


# ---------- subledger tie-out ----------
class TieOut(BaseModel):
    control_account: str
    ledger_cents: int  # the control account's balance, as a positive amount owed
    subledger_cents: int
    difference_cents: int  # subledger - ledger
    unposted: list[Invoice]
    unexplained_cents: int  # the difference the unposted invoices do not account for
    elapsed_prepaids: list[PrepaidItem] = []  # at a fiscal year-end only; the prepaid schedule is a subledger too


def tie_out(control_account: str, ledger_balance_cents: int, payables: list[Invoice]) -> TieOut:
    """Open payables must equal the payables control account. Invoices not yet in the ledger explain a gap;
    anything they do not explain is `unexplained_cents` and goes to a person."""
    ledger = -ledger_balance_cents  # a liability is a credit (negative) balance
    subledger = sum(i.amount_cents for i in payables)
    unposted = [i for i in payables if not i.posted_to_gl]
    difference = subledger - ledger
    return TieOut(
        control_account=control_account,
        ledger_cents=ledger,
        subledger_cents=subledger,
        difference_cents=difference,
        unposted=unposted,
        unexplained_cents=difference - sum(i.amount_cents for i in unposted),
    )


# ---------- variance (flux) review ----------
class Variance(BaseModel):
    account: str
    name: str
    current_cents: int
    prior_cents: int
    change_cents: int
    change_pct: float | None  # None when the prior month was zero


def flux(
    activity: dict[str, int],
    prior: dict[str, int],
    chart: dict[str, str],
) -> list[Variance]:
    """Accounts whose month moved by at least FLUX_MIN_CENTS AND at least FLUX_MIN_PCT of the prior month.
    A movement from a zero prior month has no percentage and is flagged on the amount alone."""
    out: list[Variance] = []
    for account in sorted(activity.keys() | prior.keys()):
        current, before = activity.get(account, 0), prior.get(account, 0)
        change = current - before
        pct = round(abs(change) * 100 / abs(before), 1) if before else None  # display only
        if abs(change) >= FLUX_MIN_CENTS and (not before or abs(change) * 100 >= FLUX_MIN_PCT * abs(before)):
            out.append(
                Variance(
                    account=account,
                    name=chart.get(account, account),
                    current_cents=current,
                    prior_cents=before,
                    change_cents=change,
                    change_pct=pct,
                )
            )
    return out


class PrepaidCandidate(BaseModel):
    line: ExpenseLine
    months_total: int
    months_after_period: int
    reclass_cents: int  # the part that belongs to later months


def months(start: date, end: date) -> int:
    """Whole calendar months a service period touches: 2026-11-01..2027-10-31 is 12."""
    return (end.year - start.year) * 12 + end.month - start.month + 1


def prepaid_candidates(detail: list[ExpenseLine], period: str) -> list[PrepaidCandidate]:
    """Expense lines that pay for months after `period`: the later months' share belongs in prepaid expenses.
    The share is whole cents by months (integer division); the remainder stays in the current month. A term
    wholly after the period is all prepaid; one wholly before it, or ending in it, is nothing."""
    year, month = int(period[:4]), int(period[5:7])
    out: list[PrepaidCandidate] = []
    for line in detail:
        if not line.service_start or not line.service_end or line.amount_cents < PREPAID_MIN_CENTS:
            continue
        total = months(line.service_start, line.service_end)
        # shortcut: a term starting mid-month is spread over the calendar months it touches (13 for
        # 2026-11-15..2027-11-14), upgrade when a day-aligned rule is chosen
        after = min((line.service_end.year - year) * 12 + line.service_end.month - month, total)
        if total > 1 and after > 0:
            out.append(
                PrepaidCandidate(
                    line=line,
                    months_total=total,
                    months_after_period=after,
                    reclass_cents=line.amount_cents * after // total,
                )
            )
    return out


# ---------- journal entries ----------
class JournalLine(BaseModel):
    account: str
    debit_cents: int = 0
    credit_cents: int = 0


class JournalEntry(BaseModel):
    id: str
    entity: str
    period: str
    memo: str
    source: str  # the finding this entry answers, e.g. "bank_fee:2026-11-30:-3500"
    lines: list[JournalLine]
    status: Literal["draft", "posted"] = "draft"
    prepared_by: str = ""
    prepared_via: str = ""  # the agent that drafted it for `prepared_by`
    approved_by: str = ""
    approved_via: str = ""


def entry_problems(entry: JournalEntry, chart: dict[str, str]) -> list[str]:
    """Why an entry may not be posted; empty when it may. Double-entry rules only, no judgment."""
    problems: list[str] = []
    if not re.fullmatch(PERIOD_PATTERN, entry.period):
        problems.append(f"period {entry.period!r} is not YYYY-MM")
    if len(entry.lines) < 2:
        problems.append("an entry needs at least two lines")
    for line in entry.lines:
        if line.account not in chart:
            problems.append(f"account {line.account} is not in the chart of accounts")
        if line.debit_cents < 0 or line.credit_cents < 0:
            problems.append(f"account {line.account}: negative amount")
        if (line.debit_cents > 0) == (line.credit_cents > 0):
            problems.append(f"account {line.account}: exactly one of debit and credit must be above zero")
    debits, credits = sum(x.debit_cents for x in entry.lines), sum(x.credit_cents for x in entry.lines)
    if debits != credits:
        problems.append(f"debits {debits} do not equal credits {credits}")
    return problems


def apply_entries(trial_balance: dict[str, int], entries: list[JournalEntry]) -> dict[str, int]:
    """The trial balance after `entries` (signed cents: debits add, credits subtract)."""
    adjusted = dict(trial_balance)
    for entry in entries:
        for line in entry.lines:
            adjusted[line.account] = adjusted.get(line.account, 0) + line.debit_cents - line.credit_cents
    return adjusted


# ---------- year-end ----------
def is_year_end(books: Books) -> bool:
    return int(books.period[5:7]) == books.fiscal_year_end_month


def elapsed_prepaids(schedule: list[PrepaidItem], period: str) -> list[PrepaidItem]:
    """Prepaid items still carrying a balance whose service ended in `period` or earlier: they should have been charged
    to expense. Whole calendar months, like `months()`: an item ending on any day of the period's month has elapsed."""
    here = int(period[:4]) * 12 + int(period[5:7])
    return [i for i in schedule if i.remaining_cents > 0 and i.service_end.year * 12 + i.service_end.month <= here]


def closing_entry_lines(trial_balance: dict[str, int]) -> list[JournalLine]:
    """The entry that closes every income and expense balance to retained earnings; empty when there is none.

    Each such account is cleared by the opposite side of its signed balance (a credit-balance revenue account is
    debited, a debit-balance expense account credited). The balances sum to the year's net result: a profit is a net
    credit, so retained earnings takes the matching credit; a loss takes a debit; a break-even year (net zero) has no
    retained-earnings line at all, so count the cleared accounts with `income_statement_balances`, never from the lines.
    Debits equal credits by construction. Pure arithmetic over the trial balance AFTER the period's adjusting entries;
    no model touches it.
    """
    lines: list[JournalLine] = []
    net = 0
    for account in sorted(trial_balance):
        balance = trial_balance[account]
        if balance and account_type(account) in ("revenue", "expense"):
            lines.append(JournalLine(account=account, debit_cents=max(-balance, 0), credit_cents=max(balance, 0)))
            net += balance
    if lines and net:
        lines.append(JournalLine(account=RETAINED_EARNINGS, debit_cents=max(net, 0), credit_cents=max(-net, 0)))
    return lines


def income_statement_balances(trial_balance: dict[str, int]) -> dict[str, int]:
    """Income and expense accounts that still carry a balance. After the closing entry this must be empty."""
    return {a: b for a, b in sorted(trial_balance.items()) if b and account_type(a) in ("revenue", "expense")}
