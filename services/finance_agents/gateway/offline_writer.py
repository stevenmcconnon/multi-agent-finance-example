"""The offline stand-in for the two text roles: writing an answer from the evidence and verifying it.

Owns `write_extractive` (the generate role: structured fact lines, then the best sentence of each evidence item,
each kept verbatim and cited by its index), `verify_extractive` (the verify role: a sentence not found in the
evidence is unsupported) and the sentence scoring they use. It deliberately understands and plans nothing
(gateway/offline_understanding.py), wraps no adapter or token count (gateway/fake.py) and defines no prompt format
(gateway/protocol.py).

In production: Claude Sonnet 5.5 writes the answer and Claude Haiku 5.5 checks it against the evidence.
In this demo: sentence matching and string containment do both, because the offline stub must run without cloud
spend; they are not a model and are never presented as one.
"""

from __future__ import annotations

import json
import re

from .offline_understanding import ENTITY_WORDS, words
from .protocol import ABSTAIN_TEXT, EVIDENCE_LINE

_CITE = re.compile(r"\s*\[\d+\]")
# The Researcher's structured lines (filing_assistant/evidence.py `fact_line`, its calculator line): kept, first.
_FACT_LINE = re.compile(r"XBRL concept \w+\)\.$|computed by the calculator tool\.$")
# Question words that must appear in the sentence as this phrase (a six-letter stem would let "divided" pass for
# "dividend"); also the two abbreviations a filing spells out.
_PHRASES = {
    "cfo": "chief financial officer",
    "ceo": "chief executive officer",
    "dividend": "dividend",
    "dividends": "dividend",
    "director": "director",
    "directors": "director",
}
MAX_SENTENCES = 5


# A sentence ends at . ! ? followed by space, except after a name's initial or a title ("Emma N. Walmsley", "Ms.")
# or before a lowercase letter ("Apple Inc. consummated the issuance").
_SENTENCE_END = re.compile(r"(?<=[.!?])(?<!\s[A-Z]\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bMrs\.)(?<!\bDr\.)\s+(?![a-z])")
_LIST_MARKER = re.compile(r"^\([a-z0-9]{1,3}\)\s+")  # "(b) On November 4, ..." reads as "On November 4, ..."


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(text.strip()) if s.strip()]


def _stems(text: str) -> set[str]:
    """Content words, crudely stemmed: plural "s" dropped, first six letters."""
    return {w.rstrip("s")[:6] for w in words(text)}


def _terms(question: str) -> set[str]:
    """What a sentence must match: the question's content words without entity words, as a phrase (`_PHRASES`)
    or a stem."""
    # Numbers are never terms: a sentence that merely shares "2024" and "2026" with the question does not answer it.
    return {_PHRASES.get(w) or w.rstrip("s")[:6] for w in words(question) if w not in ENTITY_WORDS and not w.isdigit()}


def _score(terms: set[str], sentence: str) -> int:
    """How many distinct question terms the sentence matches: a phrase by containment, a stem by prefix
    ("stand" matches "standing"; stems under four letters must be equal)."""
    low, stems = sentence.lower(), _stems(sentence)

    def hit(t: str) -> bool:
        if t in _PHRASES.values():
            return t in low
        return any(t == s or (min(len(t), len(s)) >= 4 and (t.startswith(s) or s.startswith(t))) for s in stems)

    return sum(hit(t) for t in terms)


def _candidate(s: str) -> bool:
    """A readable sentence, never table debris: starts with a capital letter, no exhibit-index header or
    checkbox row, and mostly letters."""
    return (
        40 <= len(s) <= 400
        and s[0].isalpha()
        and s[0].isupper()
        # form boxes, exhibit indexes and signature blocks are not prose
        and not any(junk in s for junk in ("Exhibit Number", "☐", "☒", "/s/"))
        and sum(c.isalpha() for c in s) * 2 >= sum(not c.isspace() for c in s)
    )


def _best_sentence(text: str, terms: set[str]) -> tuple[int, str]:
    """(matched question terms, sentence) for the sentence of `text` closest to the question."""
    best = (0, "")
    for s in (_LIST_MARKER.sub("", s) for s in _sentences(text)):
        if _candidate(s) and (score := _score(terms, s)) > best[0]:
            best = (score, s)
    return best


def write_extractive(prompt: str) -> str:
    """The generate role: structured fact lines first, then the most relevant sentence of each evidence item,
    best first, each kept verbatim (so the verify role can find it) and cited by its evidence index. A sentence
    qualifies only when it matches two of the question's terms (one, when the question has only one): a wrong
    sentence is worse than the abstention."""
    question = prompt.partition("QUESTION:")[2].partition("\n")[0]
    terms = _terms(question)
    need = max(min(2, len(terms)), 1)
    facts: list[str] = []
    scored: list[tuple[int, str]] = []
    for i, text in EVIDENCE_LINE.findall(prompt.partition("EVIDENCE:")[2]):
        if _FACT_LINE.search(text):
            facts.append(f"{text} [{i}]")
        elif (best := _best_sentence(text, terms))[0] >= need:
            scored.append((best[0], f"{best[1]} [{i}]"))
    scored.sort(key=lambda t: -t[0])  # stable: ties keep the reranker's order
    # A sentence sharing two words beside one sharing four is noise: keep those with at least half the best score.
    kept = [s for score, s in scored if score * 2 >= scored[0][0]][:MAX_SENTENCES]
    return " ".join(facts + kept) or ABSTAIN_TEXT


def verify_extractive(prompt: str) -> str:
    """The verify role: the JSON verdict for "ANSWER:\n...\n\nEVIDENCE:\n[n] ..."; a sentence that is not a
    verbatim part of the evidence is unsupported."""
    answer_part, _, evidence_part = prompt.partition("EVIDENCE:")
    answer = answer_part.replace("ANSWER:", "").strip()
    evidence = " ".join(" ".join(t.split()) for _, t in EVIDENCE_LINE.findall(evidence_part))
    unsupported = [s for s in _sentences(_CITE.sub("", answer)) if s and s not in evidence and s != ABSTAIN_TEXT]
    return json.dumps(
        {"grounded": not unsupported, "confidence": 0.0 if unsupported else 0.9, "unsupported_claims": unsupported}
    )
