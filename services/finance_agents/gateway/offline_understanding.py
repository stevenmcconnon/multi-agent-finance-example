"""The offline stand-in for the two small structured model roles: understanding a question and planning tools.

Owns `understand_heuristic` (intent, entities, concepts and years by regex and word lists), `plan_heuristic` (which
tools a model would propose), and the vocabulary they share (tickers, company names, concepts, stop words). It
deliberately writes no answer and verifies nothing (gateway/offline_writer.py) and wraps no adapter or token count
(gateway/fake.py). The Bedrock adapter also falls back to these two when a model call fails (gateway/bedrock.py).

In production: Claude Haiku 5.5 classifies the question and Claude Sonnet 5.5 chooses the tool calls.
In this demo: regexes and word lists do both, because the offline stub must run without cloud spend.
"""

from __future__ import annotations

import re

from ..contracts import QueryIntent, ToolCall, ToolSpec, UnderstoodQuery

KNOWN_TICKERS = {"AAPL", "MSFT", "AMZN", "GOOGL", "META", "NVDA", "TSLA", "IBM", "ORCL", "INTC"}
_COMPANY = re.compile(
    r"\b(apple|microsoft|amazon|google|alphabet|meta|facebook|nvidia|tesla|ibm|oracle|intel)\b", re.IGNORECASE
)
_COMPANY_TICKER = {
    "apple": "AAPL",
    "microsoft": "MSFT",
    "amazon": "AMZN",
    "google": "GOOGL",
    "alphabet": "GOOGL",
    "meta": "META",
    "facebook": "META",
    "nvidia": "NVDA",
    "tesla": "TSLA",
    "ibm": "IBM",
    "oracle": "ORCL",
    "intel": "INTC",
}
_NOT_TICKERS = {"US", "SEC", "EPS", "ACL", "XBRL", "CFO", "CEO"}
# Phrase -> XBRL concept (names from ingest/facts.py CONCEPTS). Order matters: a matched phrase is removed, so
# "earnings per share" is not also read as "earnings" and "net sales" not also as "net income".
_CONCEPTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?:\bearn\w*\s+)?(?<!dividend )(?<!dividends )\bper share\b|\beps\b"), "EarningsPerShareDiluted"),
    (re.compile(r"\bnet sales\b|\brevenues?\b|\bsales\b"), "Revenues"),
    (re.compile(r"\bnet income\b|\bprofits?\b|\bearn(?:ings|ed|s)?\b"), "NetIncomeLoss"),
    (re.compile(r"\btotal assets\b"), "Assets"),
    (re.compile(r"\bliabilities\b"), "Liabilities"),
    (re.compile(r"\bequity\b"), "StockholdersEquity"),
    (re.compile(r"\bcash\b"), "CashAndCashEquivalentsAtCarryingValue"),
]
_VALUE_QUESTION = re.compile(
    r"\b(?:what (?:was|were|is|are)|what did .*\b(?:earn|make|report)|how (?:much|many)|percent|margin)\b"
)
_COMPARE = re.compile(r"\b(?:change[sd]?|compar\w+|versus|vs|grow\w*|grew|increase[sd]?|decrease[sd]?)\b")
# What makes free text a request about the filings: a question word or an imperative. out_of_scope is the exception.
_REQUEST = re.compile(
    r"\b(?:what|how|when|who|whom|whose|why|which|where|did|does|do|is|are|was|were|can|could|would|will|has|have|"
    r"compare|summari[sz]e|tell|explain|show|give|describe|list|find|outline|name|identify|provide|report|discuss)\b"
)
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_TICKER = re.compile(r"\b[A-Za-z]{1,5}\b")
_TICKET = re.compile(
    r"^\s*(?:please\s+)?(?:create|open|file)\s+(?:a\s+)?ticket\b[:\s-]*(?P<title>.+)$",
    re.IGNORECASE | re.DOTALL,
)
_WORD = re.compile(r"[A-Za-z0-9]+")
_STOP = set(
    "the a an of in on to for and or is are was were be been what which who whom how did does do its it about say "
    "says said from with by that this these those as at has have had their they any such not can could would may "
    "according describe describes tell show list compare summarize summarise explain give find outline identify "
    "provide discuss please you your i me my there many much main major key most fiscal year years quarter".split()
)
# Never content: "hello", "thanks, that is great" and the like are not requests about the filings.
_SMALL_TALK = set("hello hi hey thanks thank thx bye goodbye good morning afternoon evening great cool nice".split())


def words(text: str) -> list[str]:
    """Lowercase content words: longer than two characters and not a stop word."""
    return [w for w in (m.lower() for m in _WORD.findall(text)) if len(w) > 2 and w not in _STOP]


def understand_heuristic(question: str) -> UnderstoodQuery:
    q = question.strip()
    if _TICKET.match(q):
        return UnderstoodQuery(original=question, rewritten=q, intent=QueryIntent.action)
    lower = q.lower()
    entities = {t.upper() for t in _TICKER.findall(q) if t.upper() in KNOWN_TICKERS}
    entities |= {t for t in _TICKER.findall(q) if t.isupper() and len(t) >= 2 and t not in _NOT_TICKERS}
    entities |= {_COMPANY_TICKER[name.lower()] for name in _COMPANY.findall(q)}
    concepts: list[str] = []
    rest = lower
    for pattern, concept in _CONCEPTS:
        if pattern.search(rest):
            concepts.append(concept)
            rest = pattern.sub(" ", rest)
    asks = q.endswith("?") or bool(_REQUEST.search(lower))
    # A bare "aapl revenue 2025" names a company and a figure: a request for that figure.
    keywords = bool(entities and concepts) and not asks
    if len(set(words(q)) - _SMALL_TALK) < 2 or not (asks or keywords):
        return UnderstoodQuery(original=question, rewritten=q, intent=QueryIntent.out_of_scope)
    years = list(dict.fromkeys(_YEAR.findall(q)))
    if concepts and (len(years) >= 2 or _COMPARE.search(lower)):
        intent = QueryIntent.compare
    elif concepts and (keywords or _VALUE_QUESTION.search(lower)):
        intent = QueryIntent.numeric
    else:
        intent = QueryIntent.lookup
    return UnderstoodQuery(
        original=question,
        rewritten=q.rstrip("?"),
        intent=intent,
        entities=sorted(entities),
        concepts=concepts,
        period_hint=",".join(years) or None,
    )


def plan_heuristic(question: str, understood: UnderstoodQuery, tools: list[ToolSpec]) -> list[ToolCall]:
    """What a model would propose: facts for numeric intents, a ticket on request, else search. Never a
    tool outside `tools`; the harness (Cedar in run_tool) still decides whether a call may run."""
    offered = {t.name for t in tools}
    if (m := _TICKET.match(question)) and "create_ticket" in offered:
        title = re.sub(r"^(?:to|for)\s+", "", m.group("title").strip(), flags=re.IGNORECASE)
        return [ToolCall(tool="create_ticket", arguments={"title": title[:200]})]
    calls: list[ToolCall] = []
    if understood.intent in (QueryIntent.numeric, QueryIntent.compare) and "facts_sql" in offered:
        calls += [
            ToolCall(tool="facts_sql", arguments={"entity": e, "concept": c})
            for e in understood.entities
            for c in understood.concepts
        ]
    if understood.intent not in (QueryIntent.out_of_scope, QueryIntent.action) and "search_documents" in offered:
        calls.append(
            ToolCall(
                tool="search_documents",
                arguments={
                    "query": understood.original,
                    "rewritten": understood.rewritten,
                    "intent": understood.intent.value,
                },
            )
        )
    return calls


# Company names and tickers say whose filing, not what is asked: every sentence of an Apple filing says "Apple".
ENTITY_WORDS = {w.lower() for w in (*_COMPANY_TICKER, *KNOWN_TICKERS)}
