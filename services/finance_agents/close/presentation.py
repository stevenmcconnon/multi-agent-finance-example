"""What every close agent shares about how a finding looks: the `Finding` record, the money format, the entry shapes,
stable finding ids, the number scan, and the guard that withholds an outsider's text before anything shows it.

It deliberately holds no agent and no tool call: those are in close/agents/. Nothing here calls the model.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Literal

from pydantic import BaseModel

from ..authz import audit
from ..contracts import Principal
from ..guardrails import check_input
from ..observability import metrics
from . import checks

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
