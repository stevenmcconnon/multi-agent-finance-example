"""The close team. One small class per agent with `name`, `kind` and the one method its graph node calls.

  Reconciler  deterministic  bank reconciliation and payables tie-out -> findings          (nodes bank, subledger)
  Analyst     model          flux review: prepaid reclasses, and a written, cited reason
                             for each flagged variance                                      (node flux)
  Preparer    deterministic  one draft journal entry per finding that needs one            (node prepare)
  Reviewer    deterministic  checks the books after the drafts; lists a few unflagged lines worth a look (node review)
  Controller  human          approves or rejects each entry via interrupt()                (node approve)

Every tool call goes through `harness.runner.run_tool` (policy, approval, idempotency, audit). The model writes
sentences about numbers; every number in them was computed by checks.py and reached the model as evidence.
Deterministic agents never see the gateway (tests/test_architecture.py pins this).
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date
from typing import Any, ClassVar, Literal
from uuid import NAMESPACE_URL, uuid5

from langgraph.types import interrupt
from pydantic import BaseModel

from ..agent.graph import _CITE, number_citations
from ..agent.team import Judge, Writer
from ..authz import audit
from ..contracts import Citation, Principal, ToolCall, ToolResult
from ..gateway import ABSTAIN_TEXT
from ..guardrails import check_input, check_output
from ..harness.registry import ToolRegistry
from ..harness.runner import run_tool
from ..interfaces import ModelGateway
from ..observability import metrics
from . import anomaly, checks, memory
from . import books as bk
from .checks import BankRec, JournalEntry, TieOut
from .tools import BooksSource, FluxOutput

Kind = Literal["deterministic", "model", "human"]


class Finding(BaseModel):
    id: str  # stable: the same books give the same id
    kind: str
    treatment: Literal["entry", "timing", "human", "explain"]
    level: Literal["info", "confirm", "blocker"]
    amount_cents: int
    summary: str
    evidence: dict[str, Any]  # which source and which record(s)
    entry: dict[str, Any] | None = None  # the proposed {memo, source, lines}
    flags: list[str] = []  # guardrail flags: source text withheld from the package and the model


def usd(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}${abs(cents) // 100:,}.{abs(cents) % 100:02d}"


def _entry_dict(memo: str, source: str, lines: list[checks.JournalLine]) -> dict[str, Any]:
    return {"memo": memo, "source": source, "lines": [x.model_dump() for x in lines]}


def _entry(memo: str, source: str, debit: str, credit: str, cents: int) -> dict[str, Any]:
    return _entry_dict(
        memo,
        source,
        [checks.JournalLine(account=debit, debit_cents=cents), checks.JournalLine(account=credit, credit_cents=cents)],
    )


def _distinct(seen: Counter[str], base: str) -> str:
    """The id of a finding, which is also its entry's `source`: two identical lines (same kind, date and amount) must
    stay two findings, so the second gets `#2`. The first keeps the plain id, so existing keys hold."""
    seen[base] += 1
    return base if seen[base] == 1 else f"{base}#{seen[base]}"


_NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")


def _numbers(text: str) -> set[str]:
    """Every figure in `text` as written ($8,100.00, 62.0%, each part of a date)."""
    return set(_NUMBER.findall(text))


WITHHELD = "[withheld: suspected prompt injection]"


async def _guard(principal: Principal, state: dict[str, Any], where: str, text: str) -> str:
    """Memos and vendor names are typed by outsiders. Redacted text may go on; a line that looks like an instruction
    is replaced whole (never sent to the model or shown), and its date, amount and account remain for a person.
    Only the display copy changes: the checks and the entries read the raw books by ref and amount.
    shortcut: the injection list is the chat path's pattern list, so a paraphrase passes, upgrade with the managed
    prompt-attack classifier (guardrails/bedrock.py)."""
    verdict = check_input(text)
    if verdict.injection_suspected or verdict.redactions:
        payload = {"stage": "close_input", "where": where, "injection_suspected": verdict.injection_suspected}
        await audit.record("guardrail", principal, {**payload, "redactions": verdict.redactions}, state["thread_id"])
        if verdict.injection_suspected:
            metrics.GUARDRAIL_HITS.labels("injection").inc()
        if verdict.redactions:
            metrics.GUARDRAIL_HITS.labels("redaction").inc()
    return WITHHELD if verdict.injection_suspected else verdict.redacted_question


def _principal(state: dict[str, Any]) -> Principal:
    return Principal(**state["principal"])


def _args(state: dict[str, Any]) -> dict[str, str]:
    return {"entity": state["entity"], "period": state["period"]}


async def _call(
    registry: ToolRegistry, principal: Principal, state: dict[str, Any], tool: str, arguments: dict[str, Any]
) -> ToolResult:
    return await run_tool(principal, ToolCall(tool=tool, arguments=arguments), state["thread_id"], registry)


def _failed(res: ToolResult) -> dict[str, Any]:
    return {"errors": [f"{res.tool}: {res.error}"]}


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


def _size_change(v: checks.Variance) -> int:
    """How much bigger the account got. A credit-balance account (revenue) is negative, so its size is the magnitude;
    a balance that changed sign has no common size and reads as its signed change."""
    return abs(v.current_cents) - abs(v.prior_cents) if v.current_cents * v.prior_cents >= 0 else v.change_cents


def _cite(state: dict[str, Any], tail: str, title: str) -> Citation:
    path = f"{state['entity']}/{state['period']}/{tail}"
    return Citation(document_id=uuid5(NAMESPACE_URL, f"ledger://{path}"), uri=f"ledger://{path}", title=title)


def _earlier_items(
    state: dict[str, Any], v: checks.Variance, earlier: list[dict[str, Any]]
) -> list[tuple[str, Citation]]:
    """An accepted explanation from an earlier close, as one evidence line: dated by month name (no digit enters the
    number gate), figures already masked when it was stored, and said to be a quote of that close, not of this one."""
    return [
        (
            f"In an earlier close ({date(2000, int(x['period'][5:7]), 1):%B}) a controller accepted this explanation "
            "of "
            f'{v.name}, figures omitted: "{x["text"]}"',
            _cite(state, f"memory/{v.account}/{x['period']}", f"Earlier close {v.name}"),
        )
        for x in earlier
    ]


class Analyst:
    name: ClassVar[str] = "Analyst"
    kind: ClassVar[Kind] = "model"

    def __init__(self, registry: ToolRegistry, gateway: ModelGateway) -> None:
        self.registry, self.gateway = registry, gateway

    async def review(self, state: dict[str, Any]) -> dict[str, Any]:
        principal = _principal(state)
        res = await _call(self.registry, principal, state, "flux_analysis", _args(state))
        if not res.ok:
            return _failed(res)
        flux = FluxOutput(**res.output)
        findings: list[Finding] = []
        commentary: list[dict[str, Any]] = []
        errors: list[str] = []
        seen: Counter[str] = Counter()
        ranker = anomaly.ranker_for(
            state["entity"], state["period"]
        )  # a suggestion about order; nothing below reads it
        attention: dict[str, dict[str, Any]] = {}
        for c in flux.prepaid_candidates:
            line = c.line.model_copy(
                update={"memo": await _guard(principal, state, f"expense:{c.line.date}", c.line.memo)}
            )
            source = _distinct(seen, f"prepaid_reclass:{line.date}:{c.reclass_cents}")
            if ranker and (a := ranker.line(c.line)):
                attention[source] = a
            findings.append(
                Finding(
                    id=source,
                    kind="prepaid_reclass",
                    treatment="entry",
                    level="confirm",
                    amount_cents=c.reclass_cents,
                    summary=f"{usd(line.amount_cents)} paid {line.date} for {line.memo} covers "
                    f"{c.months_total} months; "
                    f"{c.months_after_period} of {c.months_total} months fall after {state['period']}, so "
                    f"{usd(c.reclass_cents)} belongs in prepaid expenses (FIN-POL-004).",
                    evidence={"source": "expense_detail", "line": line.model_dump(mode="json")},
                    flags=[WITHHELD] if line.memo == WITHHELD else [],
                    entry=_entry(
                        f"Reclassify {line.memo} to prepaid", source, bk.PREPAID, line.account, c.reclass_cents
                    ),
                )
            )
        for v in flux.variances:
            items, found, withheld = await self._evidence(principal, state, v, flux)
            errors += found
            question = f"Why did {v.name} change, and what does the prepaid expense policy require?"
            # A withheld line means the model would explain a variance from partial evidence: a person does it.
            text, citations, grounded, verifier = (
                ("", [], False, "") if withheld else await self._explain(question, items)
            )
            earlier = await memory.earlier_explanations(principal.org_id, state["entity"], state["period"], v.account)
            if grounded and earlier:
                # Memory may only improve the words of an explanation that stands without it: whether this variance is
                # explained or goes to a person was decided above, from this period's evidence alone. The second draft
                # meets the same number gate and verifier, and costs a second model call and check (not measured).
                more = await self._explain(question, items + _earlier_items(state, v, earlier))
                if more[2]:
                    text, citations, grounded, verifier = more
            size = _size_change(v)
            if ranker and (a := ranker.variance(v.account, v.current_cents, flux.detail.get(v.account, []))):
                attention[f"variance:{v.account}:{state['period']}"] = a
            move = "rose" if size > 0 else "fell"
            pct = f" ({v.change_pct}%)" if v.change_pct is not None else ""
            note = "the explanation is attached." if grounded else "explanation needed from a person."
            findings.append(
                Finding(
                    id=f"variance:{v.account}:{state['period']}",
                    kind="variance",
                    treatment="explain" if grounded else "human",  # an unexplained variance is for a person
                    level="confirm",
                    amount_cents=v.change_cents,
                    summary=f"{v.name} {move} {usd(abs(size))}{pct} from the prior month; {note}",
                    evidence={"source": "general_ledger", "variance": v.model_dump(mode="json"), "withheld": withheld},
                    flags=[WITHHELD] if withheld else [],
                )
            )
            commentary.append(
                {
                    "account": v.account,
                    "text": text,
                    "citations": [c.model_dump(mode="json") for c in citations],
                    "grounded": grounded,
                    "verifier_model": verifier,
                    **({"from_earlier_closes": earlier} if earlier else {}),
                }
            )
        return {
            # `attention` is added to the dump, not the model, so with the scorer off the findings are unchanged
            "findings": [
                {**f.model_dump(mode="json"), **({"attention": attention[f.id]} if f.id in attention else {})}
                for f in findings
            ],
            "commentary": commentary,
            "errors": errors,
        }

    async def _evidence(
        self, principal: Principal, state: dict[str, Any], v: checks.Variance, flux: FluxOutput
    ) -> tuple[list[tuple[str, Citation]], list[str], list[dict[str, Any]]]:
        """Computed sentences first (one each, so a writer can quote them whole), then the policy chunks, then the
        deterministic fields (date, amount, account) of each line whose memo was withheld."""
        withheld: list[dict[str, Any]] = []
        pct = f" ({v.change_pct}%)" if v.change_pct is not None else ""
        size = _size_change(v)
        items = [
            (
                f"{v.name} was {usd(abs(v.current_cents))} in {state['period']} against {usd(abs(v.prior_cents))} in "
                f"the prior month, a change of {'+' if size > 0 else ''}{usd(size)}{pct}.",
                _cite(state, v.account, f"General ledger {v.account} {v.name}"),
            )
        ]
        for x in flux.detail.get(v.account, []):
            memo = await _guard(principal, state, f"expense:{x.date}", x.memo)
            if memo == WITHHELD:
                withheld.append({"account": x.account, "date": str(x.date), "amount_cents": x.amount_cents})
                continue
            covers = (
                f", covering {x.service_start} to {x.service_end} "
                f"({checks.months(x.service_start, x.service_end)} months)"
                if x.service_start and x.service_end
                else ""
            )
            items.append(
                (
                    f"{v.name} includes {usd(x.amount_cents)} posted {x.date} for {memo}{covers}.",
                    _cite(state, f"{v.account}/{x.date}", f"Ledger detail {v.account} {x.date}"),
                )
            )
        # No account name: a policy never names one, and with it the database adapter's reranker scored the prepaid
        # policy -0.8, under its relevance floor (0.0), against +0.4 without it.
        res = await _call(
            self.registry,
            principal,
            state,
            "search_documents",
            {"query": "prepaid expenses and variance review policy"},
        )
        if not res.ok:
            return items, [f"search_documents: {res.error}"], withheld
        items += [(c["content"], cite) for c, cite in zip(res.output["chunks"], res.citations, strict=True)]
        return items, [], withheld

    async def _explain(self, question: str, items: list[tuple[str, Citation]]) -> tuple[str, list[Citation], bool, str]:
        """(text, citations, grounded, verifier model). Not grounded means the text is withheld."""
        draft, _ = await Writer(self.gateway).draft({"question": question}, items)
        if draft.strip() == ABSTAIN_TEXT:
            return "", [], False, ""
        # Rule 1 in code, not in the verifier's opinion: a figure the evidence does not hold withholds the draft.
        # shortcut: digits only, so a figure spelled out in words passes this gate, upgrade with a number parser.
        if _numbers(_CITE.sub("", draft)) - _numbers(" ".join(t for t, _ in items)):
            return "", [], False, ""
        verdict, _ = await Judge(self.gateway).verify({"draft": draft}, items)
        if not verdict.grounded:
            return "", [], False, verdict.verifier_model
        text, citations = number_citations(draft.strip(), items)
        out = check_output(text, len(citations))  # the chat path's output check; an uncited claim fails closed
        if out.uncited:
            return "", [], False, verdict.verifier_model
        return out.text, citations, True, verdict.verifier_model


class Preparer:
    name: ClassVar[str] = "Preparer"
    kind: ClassVar[Kind] = "deterministic"

    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    async def draft(self, state: dict[str, Any]) -> dict[str, Any]:
        entries: list[dict[str, Any]] = []
        refused: list[dict[str, Any]] = []
        for f in (x for x in state["findings"] if x["treatment"] == "entry"):
            res = await _call(
                self.registry, _principal(state), state, "propose_journal_entry", {**_args(state), **f["entry"]}
            )
            if res.ok:
                earlier = await memory.earlier_for_entry(
                    _principal(state).org_id, state["entity"], state["period"], memory.pattern_of(res.output, f)
                )
                entries.append({**res.output, **({"from_earlier_closes": earlier} if earlier else {})})
            else:
                refused.append(
                    Finding(
                        id=f"entry_refused:{f['id']}",
                        kind="entry_refused",
                        treatment="human",
                        level="confirm",
                        amount_cents=f["amount_cents"],
                        summary=f"The entry for '{f['id']}' was refused ({res.error}); a person must handle it.",
                        evidence={"source": "propose_journal_entry", "finding": f["id"]},
                    ).model_dump(mode="json")
                )
        entries.sort(key=lambda e: e["source"])
        return {
            "entries": entries,
            "findings": refused,
        }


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
        findings: list[dict[str, Any]] = []
        adjusted = checks.apply_entries(books.trial_balance, drafted)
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
        for entry in drafted:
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


class Controller:
    name: ClassVar[str] = "Controller"
    kind: ClassVar[Kind] = "human"

    def ask(self, package: dict[str, Any]) -> dict[str, Any]:
        """Suspends the run. The resume value is {"approved": [entry ids], "rejected": {entry id: note}}."""
        return interrupt(package)
