"""Analyst (model): the flux review. It proposes prepaid reclasses and writes a cited reason for each flagged variance
(graph node `flux`).

It owns the only model calls in the close, and the two gates on them: the number gate (presentation.number_gate: every
money figure, percentage, date and number in a draft, with its sign, and every rose/fell-type word, must be in this
period's evidence, or the draft is withheld) and the citation check. It originates no accounting amount or journal
line: every figure reaches it as evidence from checks.py, it may repeat those, and an unexplained variance goes to a
person. Code does not check a number spelled out in words, a true figure put on the wrong account or period, or a
direction word outside the gate's lists: the verifier model checks those, and it is a model, not a proof.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any, ClassVar
from uuid import NAMESPACE_URL, uuid5

from ...contracts import Citation, Principal
from ...filing_assistant.agents import Judge, Writer
from ...filing_assistant.citations import number_citations
from ...gateway import ABSTAIN_TEXT
from ...guardrails import check_output
from ...harness.registry import ToolRegistry
from ...interfaces import ModelGateway
from .. import anomaly, checks, memory
from .. import books as bk
from ..presentation import WITHHELD, Finding, Kind, _distinct, _entry, _guard, number_gate, usd
from ..tool_contracts import FluxOutput
from .plumbing import _args, _call, _failed, _principal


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
                more = await self._explain(question, items, _earlier_items(state, v, earlier))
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
        # Each ledger citation carries the sentence it stands for, as a policy citation carries its chunk: a reader (or
        # the judge in evals/close/judge_variance.py) can check a cited figure without the books. The memo in it has
        # already been through _guard. Found missing by the first live judge run.
        items = [(text, cite.model_copy(update={"snippet": text})) for text, cite in items]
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

    async def _explain(
        self, question: str, items: list[tuple[str, Citation]], earlier: list[tuple[str, Citation]] | None = None
    ) -> tuple[str, list[Citation], bool, str]:
        """(text, citations, grounded, verifier model). Not grounded means the text is withheld. `earlier` (quotes of
        earlier closes) is evidence for the writer and the verifier, never for the number gate: an old month's "rose"
        must not make this month's "rose" pass."""
        evidence = items + (earlier or [])
        draft, _ = await Writer(self.gateway).draft({"question": question}, evidence)
        if draft.strip() == ABSTAIN_TEXT:
            return "", [], False, ""
        # Rule 1 in code, not in the verifier's opinion; what it proves and what it does not: presentation.number_gate.
        # shortcut: figures spelled out in words pass this gate, upgrade with a number parser.
        if number_gate(draft, " ".join(t for t, _ in items)):
            return "", [], False, ""
        verdict, _ = await Judge(self.gateway).verify({"draft": draft}, evidence)
        if not verdict.grounded:
            return "", [], False, verdict.verifier_model
        text, citations = number_citations(draft.strip(), evidence)
        out = check_output(text, len(citations))  # the chat path's output check; an uncited claim fails closed
        if out.uncited:
            return "", [], False, verdict.verifier_model
        return out.text, citations, True, verdict.verifier_model
