"""Reconciler (deterministic): the bank reconciliation and the payables tie-out, one finding per exception
(graph nodes `bank` and `subledger`).

It owns turning `bank_reconciliation` and `subledger_tieout` tool output into findings. It deliberately never imports
the model gateway (tests/test_architecture.py pins it) and never writes an amount: every figure comes from checks.py.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, ClassVar

from ...harness.registry import ToolRegistry
from .. import books as bk
from ..checks import BankRec, TieOut
from ..presentation import WITHHELD, Finding, Kind, _distinct, _entry, _guard, usd
from .plumbing import _args, _call, _failed, _principal


class Reconciler:
    name: ClassVar[str] = "Reconciler"
    kind: ClassVar[Kind] = "deterministic"

    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    async def bank(self, state: dict[str, Any]) -> dict[str, Any]:
        res = await _call(self.registry, _principal(state), state, "bank_reconciliation", _args(state))
        if not res.ok:
            return _failed(res)
        rec = BankRec(**res.output)
        out: list[Finding] = []
        principal = _principal(state)
        seen: Counter[str] = Counter()

        async def shown(line: bk.CashLine) -> bk.CashLine:
            return line.model_copy(update={"memo": await _guard(principal, state, f"bank:{line.date}", line.memo)})

        def add(
            kind: str, line: bk.CashLine, treatment: Any, level: Any, summary: str, source: str, entry: Any = None
        ) -> None:
            fid = _distinct(seen, f"{kind}:{line.date}:{line.amount_cents}")
            out.append(
                Finding(
                    id=fid,
                    kind=kind,
                    treatment=treatment,
                    level=level,
                    amount_cents=line.amount_cents,
                    summary=summary,
                    evidence={"source": source, "line": line.model_dump(mode="json")},
                    flags=[WITHHELD] if line.memo == WITHHELD else [],
                    entry=entry(fid) if entry else None,
                )
            )

        for raw in rec.outstanding_checks:
            x = await shown(raw)
            add(
                "outstanding_check",
                x,
                "timing",
                "info",
                f"Check {x.ref} ({x.memo}) for {usd(-x.amount_cents)} "
                f"dated {x.date} has not cleared the bank; timing only, no entry.",
                "books_cash",
            )
        for raw in rec.deposits_in_transit:
            x = await shown(raw)
            add(
                "deposit_in_transit",
                x,
                "timing",
                "info",
                f"Deposit {x.ref} for {usd(x.amount_cents)} dated {x.date} "
                "is not on the bank statement yet; timing only, no entry.",
                "books_cash",
            )
        for raw in rec.bank_only:
            x = await shown(raw)
            if raw.amount_cents < 0 and re.search(r"\bfees?\b|\bservice charge", raw.memo, re.IGNORECASE):
                add(
                    "bank_fee",
                    x,
                    "entry",
                    "confirm",
                    f"The bank charged {usd(-x.amount_cents)} on {x.date} "
                    f"('{x.memo}') and the books do not show it; propose a bank fee entry.",
                    "bank_statement",
                    entry=lambda src, x=x: _entry(f"Bank fee {x.date}", src, bk.BANK_FEES, bk.CASH, -x.amount_cents),
                )
            else:  # FIN-POL-002: a receipt the books cannot identify is never booked automatically
                add(
                    "unidentified_bank_item",
                    x,
                    "human",
                    "confirm",
                    f"The bank shows {usd(x.amount_cents)} on "
                    f"{x.date} ('{x.memo}') that the books cannot identify; a person must identify it first "
                    "(FIN-POL-002).",
                    "bank_statement",
                )
        for m in rec.mismatches:
            out.append(
                Finding(
                    id=f"amount_mismatch:{m.ref}",
                    kind="amount_mismatch",
                    treatment="human",
                    level="confirm",
                    amount_cents=abs(m.bank_cents - m.book_cents),
                    summary=f"{m.ref} is recorded at {usd(abs(m.book_cents))} "
                    f"but the bank cleared {usd(abs(m.bank_cents))}, "
                    f"a difference of {usd(abs(m.bank_cents - m.book_cents))}; "
                    "a person must investigate (FIN-POL-002).",
                    evidence={"source": "books_cash_and_bank_statement", "mismatch": m.model_dump(mode="json")},
                )
            )
        if rec.unexplained_cents:
            out.append(
                _unexplained("bank", rec.unexplained_cents, {"bank_reconciliation": rec.model_dump(mode="json")})
            )
        return {"findings": [f.model_dump(mode="json") for f in out]}

    async def subledger(self, state: dict[str, Any]) -> dict[str, Any]:
        res = await _call(self.registry, _principal(state), state, "subledger_tieout", _args(state))
        if not res.ok:
            return _failed(res)
        tie = TieOut(**res.output)
        out: list[Finding] = []
        seen: Counter[str] = Counter()
        for raw in tie.unposted:
            inv = raw.model_copy(
                update={"vendor": await _guard(_principal(state), state, f"invoice:{raw.number}", raw.vendor)}
            )
            source = _distinct(seen, f"unposted_invoice:{inv.number}")
            out.append(
                Finding(
                    id=source,
                    kind="unposted_invoice",
                    treatment="entry",
                    level="confirm",
                    amount_cents=inv.amount_cents,
                    summary=f"Invoice {inv.number} from {inv.vendor} for {usd(inv.amount_cents)} dated {inv.date} is "
                    "in payables but not in the ledger; propose an entry.",
                    evidence={"source": "payables_subledger", "invoice": inv.model_dump(mode="json")},
                    flags=[WITHHELD] if inv.vendor == WITHHELD else [],
                    entry=_entry(
                        f"Invoice {inv.number} {inv.vendor}", source, inv.expense_account, bk.PAYABLES, inv.amount_cents
                    ),
                )
            )
        for raw_item in tie.elapsed_prepaids:  # year-end only: the service has run, so the balance is expense
            item = raw_item.model_copy(
                update={
                    "memo": await _guard(_principal(state), state, f"prepaid:{raw_item.service_end}", raw_item.memo)
                }
            )
            source = _distinct(seen, f"elapsed_prepaid:{item.service_end}:{item.remaining_cents}")
            out.append(
                Finding(
                    id=source,
                    kind="elapsed_prepaid",
                    treatment="entry",
                    level="confirm",
                    amount_cents=item.remaining_cents,
                    summary=f"Prepaid '{item.memo}' still carries {usd(item.remaining_cents)} but its service ended "
                    f"{item.service_end}; charge it to expense before the year closes (FIN-POL-004).",
                    evidence={"source": "prepaid_schedule", "item": item.model_dump(mode="json")},
                    flags=[WITHHELD] if item.memo == WITHHELD else [],
                    entry=_entry(
                        f"Expense elapsed prepaid {item.memo}",
                        source,
                        item.expense_account,
                        bk.PREPAID,
                        item.remaining_cents,
                    ),
                )
            )
        if tie.unexplained_cents:
            out.append(_unexplained("payables", tie.unexplained_cents, {"tie_out": tie.model_dump(mode="json")}))
        return {"findings": [f.model_dump(mode="json") for f in out]}


def _unexplained(where: str, cents: int, evidence: dict[str, Any]) -> Finding:
    return Finding(
        id=f"unexplained_difference:{where}",
        kind="unexplained_difference",
        treatment="human",
        level="blocker",
        amount_cents=cents,
        summary=f"The {where} reconciliation leaves {usd(cents)} unexplained; nothing is posted until it proves.",
        evidence={"source": where, **evidence},
    )
