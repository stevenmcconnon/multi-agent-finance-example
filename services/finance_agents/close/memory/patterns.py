"""The pure rules that turn text and entries into memory keys: cleaning, figure masking, amount bands and the pattern.

It owns what two entries having "the same pattern" means and how untrusted text is made safe to store and to quote.
It deliberately does not read or write any row, check a role, or know a namespace: that is `service.py`, which calls
these functions, and `store.py` holds the rows. Nothing here does input or output, so each rule is a plain function.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

from ...filing_assistant.citations import _CITE
from ...guardrails import check_input

# The same text as presentation.WITHHELD; tests/test_close_memory_store.py pins it.
WITHHELD = "[withheld: suspected prompt injection]"
_DATE = re.compile(r"\d{4}-\d{2}(?:-\d{2})?")
_FIGURE = re.compile(r"\$?\d[\d,]*(?:\.\d+)?%?")


class Pattern(BaseModel):
    kind: str
    vendor: str  # normalized: lowercase letters, first four words; empty when the text was withheld
    accounts: str  # the entry's accounts, sorted, joined with +
    band: str  # amount band, so "a $35 fee" and "a $3,500 fee" read differently

    @property
    def key(self) -> str:
        return f"{self.kind}|{self.vendor}|{self.accounts}"


# ---------- text: untrusted when stored and again when recalled ----------
def clean(text: str, limit: int = 300) -> str:
    """Redacted (card, SSN, e-mail, phone) and, if it reads like an instruction to a model, withheld whole."""
    verdict = check_input(text)
    return WITHHELD if verdict.injection_suspected else verdict.redacted_question[:limit]


def mask_figures(text: str) -> str:
    """An explanation's figures belong to its own period. Masked, a remembered sentence adds no figure to anything
    the number gate (presentation.number_gate) could read, so it cannot launder an old figure into this month's text.
    The citation markers go too: they are positions in an old prompt."""
    return _FIGURE.sub("[earlier figure]", _DATE.sub("[earlier date]", _CITE.sub("", text))).strip()


def _words(raw: str) -> str:
    return "" if raw == WITHHELD else " ".join(re.sub(r"[^a-z]+", " ", raw.lower()).split()[:4])


def _band(cents: int) -> str:
    cents = abs(cents)
    for limit, label in ((10_000, "under $100"), (100_000, "$100 to $1,000"), (1_000_000, "$1,000 to $10,000")):
        if cents < limit:
            return label
    return "$10,000 or more"


def pattern_of(entry: dict[str, Any], finding: dict[str, Any]) -> Pattern:
    """What makes two entries alike: the finding's kind, the vendor or memo text it came from, the accounts touched."""
    src = finding["evidence"].get("invoice") or finding["evidence"].get("line") or {}
    return Pattern(
        kind=finding["kind"],
        vendor=_words(src.get("vendor") or src.get("memo") or ""),
        accounts="+".join(sorted({x["account"] for x in entry["lines"]})),
        band=_band(finding["amount_cents"]),
    )
