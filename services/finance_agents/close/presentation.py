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
from ..filing_assistant.citations import _CITE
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


# A sign counts only where it cannot be a hyphen: not after a letter, digit, point or percent (2026-09, FIN-POL-004).
_FIGURE = re.compile(
    r"(?P<date>\b\d{4}-\d{2}(?:-\d{2})?\b)"
    r"|(?:(?<![\w.%])(?P<sign>[-+\u2212]))?(?P<usd>\$)?(?P<num>\d+(?:,\d{3})*(?:\.\d+)?)(?P<pct>%)?"
)
_PARENS = re.compile(r"\(\$(\d[\d,]*(?:\.\d+)?)\)")  # accounting notation: ($1,000.00) is -$1,000.00
_UP = frozenset(
    "rose rise rises rising risen increase increased increases increasing up higher grew grow grows growth".split()
)
_DOWN = frozenset(
    "fell fall falls falling fallen decrease decreased decreases decreasing down lower drop dropped drops decline "
    "declined declines declining".split()
)
Figure = tuple[str, str, str]  # (type, sign, value): ("money", "-", "1000"), ("percent", "", "62"), ("date", "", ...)


def _numbers(text: str) -> set[Figure]:
    """Every figure in `text`, typed: money, percent, date or number. Money and percentages keep their sign ("+", "-"
    or ""); a date or other number has none. The value is the written digits without thousands separators, leading
    integer zeros, trailing fractional zeros or a bare point, so $8,100 and $8,100.00 are one figure, 007 is 7 and 0.0
    is 0. It is compared as text and never rounded: a decimal context keeps 28 digits and would make two long figures
    that differ after them one value."""
    out: set[Figure] = set()
    for m in _FIGURE.finditer(_PARENS.sub(r"-$\1", text)):
        if m["date"]:
            out.add(("date", "", m["date"]))
            continue
        kind = "percent" if m["pct"] else "money" if m["usd"] else "number"
        sign = (m["sign"] or "").replace("\u2212", "-") if kind != "number" else ""  # \u2212: a typographic minus
        whole, _, frac = m["num"].replace(",", "").partition(".")
        frac = frac.rstrip("0")
        out.add((kind, sign, (whole.lstrip("0") or "0") + (f".{frac}" if frac else "")))
    return out


# "falls under the policy", "falls within the period": a classification, not a direction. A live model wrote the
# first in a true draft and the gate withheld it; the phrase is removed before direction words are read.
_IDIOM = re.compile(r"\b(?:fall|falls|fell|falling|fallen)\s+(?:under|within|into|outside)\b")


def _directions(text: str) -> set[str]:
    words = set(re.findall(r"[a-z]+", _IDIOM.sub(" ", text.lower())))
    return {d for d, listed in (("up", _UP), ("down", _DOWN)) if words & listed}


def number_gate(draft: str, evidence: str) -> list[str]:
    """What in a model's draft code cannot find in its evidence; empty means the draft passes. The evidence is the
    sentences code built for this period (analyst._evidence) and the policy text, joined; citation markers ([1]) are
    removed from the draft first. The rule, per explanation:

      draft holds                                    evidence holds                        result
      a figure: money, percent, date or number       the same type and value               allowed
      $1,000.00                                      only 1,000.00% or 1,000.00            withheld (type differs)
      a signed figure: +$3,100.00, -$1,000.00,       the same type, sign and value         allowed
        ($1,000.00), -10.0%
      +$3,100.00                                     only -$3,100.00 or $3,100.00          withheld (sign differs)
      an unsigned money figure or percentage         the same type and value, any sign     allowed (a magnitude;
                                                                                             its direction is the
                                                                                             next two rows)
      a word from _UP (rose, increased, up, ...)     a word from _UP or a +figure          allowed
      a word from _UP                                neither (only -figures, _DOWN words)  withheld
      a word from _DOWN (fell, decreased, ...)       a word from _DOWN or a -figure        allowed, else withheld
      a figure absent from the evidence              -                                     withheld
      a figure written another way: $8,100,          $8,100.00, 7, or a long figure equal  allowed; compared as
        007, a figure past 28 digits                   digit for digit                       text, never rounded

    Not enforced, so not proven by code: a number spelled out in words ("nine thousand"); a true figure or direction
    put on the wrong account, line or period inside the same evidence (each is found somewhere in it); a direction
    word outside the two lists ("climbed"). The second-model verifier is the control for those, and it is a model,
    not a proof. A listed word counts wherever it stands ("paid down" is down), which can withhold a true draft: a
    person then explains the variance. One idiom is exempt ("falls under", "falls within", "falls into", "falls
    outside"): a classification, found withheld in a live run."""
    held = _numbers(evidence)
    sizes = {(kind, value) for kind, _, value in held}
    said = _numbers(_CITE.sub("", draft))
    out = [f"{s}{v} ({k})" for k, s, v in sorted(said - held) if s or (k, v) not in sizes]  # dates, numbers: unsigned
    signs = {s for _, s, _ in held}
    supported = _directions(evidence) | {d for d, s in (("up", "+"), ("down", "-")) if s in signs}
    return out + [f"direction {d}" for d in sorted(_directions(draft) - supported)]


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
