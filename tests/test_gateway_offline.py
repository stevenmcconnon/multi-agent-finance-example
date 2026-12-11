"""The offline gateway stub: understanding, tool planning and extractive writing, with no model call."""

from __future__ import annotations

import pytest
from finance_agents.contracts import ModelRole, QueryIntent
from finance_agents.gateway import ABSTAIN_TEXT, FakeGateway, format_evidence
from finance_agents.gateway.offline_understanding import understand_heuristic
from gateway_helpers import ALL, FACTS, SEARCH
from gateway_helpers import plan as _plan


async def test_fake_plans_facts_then_search_for_a_numeric_question():
    calls = await _plan(FakeGateway(), "What was AAPL revenue in 2023?", ALL)
    assert [c.tool for c in calls] == ["facts_sql", "search_documents"]
    assert calls[0].arguments == {"entity": "AAPL", "concept": "Revenues"}


async def test_fake_plans_search_for_a_lookup():
    calls = await _plan(FakeGateway(), "What did AAPL say about net sales?", ALL)
    assert [c.tool for c in calls] == ["search_documents"]
    assert calls[0].arguments["intent"] == "lookup" and calls[0].arguments["query"].startswith("What did")


@pytest.mark.parametrize(
    "question", ["Create a ticket: review ACLs", "please open a ticket review ACLs", "file a ticket - review ACLs"]
)
async def test_fake_plans_create_ticket_on_request(question):
    calls = await _plan(FakeGateway(), question, ALL)
    assert [c.tool for c in calls] == ["create_ticket"] and calls[0].arguments == {"title": "review ACLs"}


async def test_fake_never_plans_a_tool_it_was_not_offered():
    assert await _plan(FakeGateway(), "Create a ticket: review ACLs", [SEARCH, FACTS]) == []
    calls = await _plan(FakeGateway(), "What was AAPL revenue in 2023?", [SEARCH])
    assert [c.tool for c in calls] == ["search_documents"]


# ---------- the offline stub ----------
@pytest.mark.parametrize(
    "question, intent, entities, concepts, period",
    [
        ("What risks does Apple describe about its supply chain?", "lookup", ["AAPL"], [], None),
        ("What was Apple's revenue in fiscal 2026?", "numeric", ["AAPL"], ["Revenues"], "2026"),
        (
            "How did Apple's net income change from fiscal 2024 to fiscal 2026?",
            "compare",
            ["AAPL"],
            ["NetIncomeLoss"],
            "2024,2026",
        ),
        ("Which Microsoft director is not standing for re-election?", "lookup", ["MSFT"], [], None),
        ("Create a ticket to review Apple's 10-K risk section", "action", [], [], None),
        ("please open a ticket about the audit", "action", [], [], None),
        ("What were microsoft's earnings per share in 2025?", "numeric", ["MSFT"], ["EarningsPerShareDiluted"], "2025"),
        (
            "How much cash and total assets did NVIDIA report?",
            "numeric",
            ["NVDA"],
            ["Assets", "CashAndCashEquivalentsAtCarryingValue"],
            None,
        ),
        ("What does Amazon say about profit growth?", "compare", ["AMZN"], ["NetIncomeLoss"], None),
        ("Write me a poem about autumn.", "out_of_scope", [], [], None),
        # out_of_scope is the exception: empty, small talk, under two content words, or nothing like a request
        ("", "out_of_scope", [], [], None),
        ("hello", "out_of_scope", [], [], None),
        ("Thanks, that is great!", "out_of_scope", [], [], None),
        ("Revenue?", "out_of_scope", [], [], None),
        ("Apple rocks", "out_of_scope", [], [], None),
        ("What is the weather today?", "lookup", [], [], None),
        # imperatives about the filings are in scope
        ("Compare Apple and Microsoft revenue", "compare", ["AAPL", "MSFT"], ["Revenues"], None),
        ("Summarize Apple's risk factors", "lookup", ["AAPL"], [], None),
        ("Tell me about Microsoft's board", "lookup", ["MSFT"], [], None),
        # known tickers in any case, as whole words; an abbreviation is not a ticker
        ("what was aapl revenue in 2025", "numeric", ["AAPL"], ["Revenues"], "2025"),
        ("aapl revenue 2025", "numeric", ["AAPL"], ["Revenues"], "2025"),
        ("What does the metadata say about revenue?", "lookup", [], ["Revenues"], None),
        ("Who is Apple's CFO?", "lookup", ["AAPL"], [], None),
        # per share / EPS is its own concept; earnings alone is net income
        ("What did Apple earn per share in fiscal 2026?", "numeric", ["AAPL"], ["EarningsPerShareDiluted"], "2026"),
        ("What is Microsoft's EPS?", "numeric", ["MSFT"], ["EarningsPerShareDiluted"], None),
        ("What were Apple's earnings in 2026?", "numeric", ["AAPL"], ["NetIncomeLoss"], "2026"),
        ("How much did Apple earn in 2026?", "numeric", ["AAPL"], ["NetIncomeLoss"], "2026"),
        ("What did AAPL say about net sales?", "lookup", ["AAPL"], ["Revenues"], None),
        # comparison words make it a compare
        ("How much did Apple's revenue increase?", "compare", ["AAPL"], ["Revenues"], None),
        ("What was Apple's revenue compared to 2024?", "compare", ["AAPL"], ["Revenues"], "2024"),
    ],
)
def test_understand_heuristic(question, intent, entities, concepts, period):
    u = understand_heuristic(question)
    assert (u.intent, u.entities, u.concepts, u.period_hint) == (QueryIntent(intent), entities, concepts, period)


async def _write(question: str, evidence: list[str]) -> str:
    prompt = f"QUESTION: {question}\n\nEVIDENCE:\n{format_evidence(evidence)}"
    text, usage = await FakeGateway().complete(ModelRole.generate, "sys", [{"role": "user", "content": prompt}])
    assert usage.model == "offline-stub"
    return text


async def test_stub_writer_picks_the_relevant_sentence_and_skips_fragments():
    relevant = "The Company depends on single-source suppliers, which exposes its supply chain to disruption."
    chunk = f"and other matters described below. Item 1A covers many topics in general terms only. {relevant}"
    fact = (
        "AAPL revenue for the fiscal year ended 2026-09-26: "
        "$478.83 billion (USD 478,834,000,000; XBRL concept Revenues)."
    )
    text = await _write(
        "What risks does Apple describe about its supply chain?",
        [
            "Indicate by check mark whether the registrant has supply chain risks described ☐ Yes ☒ No today.",
            chunk,
            "Unrelated remarks about the weather in Cupertino on a sunny afternoon in late spring.",
            fact,
            "Supply risks.",
        ],
    )
    assert text == f"{fact} [4] {relevant} [2]"  # the structured fact first, then the best sentence, verbatim
    assert await _write("Which director plans to retire?", [chunk]) == ABSTAIN_TEXT


async def test_stub_writer_keeps_at_most_five_sentences_and_drops_weak_matches():
    weak = [f"Paragraph {i} mentions the supply chain in passing and nothing else at all today." for i in range(6)]
    strong = "Supply chain risks exist because of reliance on outsourcing partners located in a few regions."
    one = ["A sentence that mentions the supply of parts and shares only that single word with it."]
    q = "What supply chain risks exist in outsourcing?"
    assert (await _write(q, weak)).count("[") == 5  # equal scores: the first five
    assert await _write(q, [*weak, strong]) == f"{strong} [7]"  # two shared words beside five is noise
    assert await _write(q, one) == ABSTAIN_TEXT  # one shared word never qualifies when the question has two


EXHIBITS = (
    "Exhibits. 2 Exhibit Number Exhibit Description 1.1 Underwriting Agreement, dated November 5, 2026, among Apple "
    "Inc. and the several underwriters named therein 4.1 Officer's Certificate of Apple Inc., dated November 9, 2026."
)
CLOUD = (
    "These amounts are included in Server products and cloud services, Microsoft 365 Commercial products and cloud "
    "services, LinkedIn, and Dynamics products and cloud services in the table above."
)


@pytest.mark.parametrize(
    "question, evidence",
    [
        ("Who is Apple's CFO?", EXHIBITS),  # shared only "Apple": an entity word says whose filing, not what
        ("What notes did Apple issue in November 2026?", EXHIBITS),  # an exhibit index is not a sentence
        ("What is Microsoft's dividend?", CLOUD),  # shared only "Microsoft"
        ("What is Microsoft's dividend?", "The board was divided over Microsoft's plans for the coming fiscal year."),
        ("What were net sales in 2026?", "47,112 net sales 2026 | 39,220 | 12 % | (3) % | 2026 2025 2024 | 10 | 11"),
        ("What were net sales in 2026?", "2026 net sales grew in every segment the Company reports on, it said."),
    ],
)
async def test_stub_writer_abstains_rather_than_quote_a_wrong_sentence(question, evidence):
    assert await _write(question, [evidence]) == ABSTAIN_TEXT


async def test_stub_writer_matches_spelled_out_titles_and_whole_words():
    cfo = "Kevan Parekh has served as Senior Vice President and Chief Financial Officer since January 2025."
    assert await _write("Who is Apple's CFO?", [EXHIBITS, cfo]) == f"{cfo} [2]"
    paid = "The Company declared a quarterly dividend of $0.91 per share payable in December 2026."
    assert await _write("What is Microsoft's dividend?", [CLOUD, paid]) == f"{paid} [2]"
    notes = "On November 10, 2026, Apple Inc. consummated the issuance and sale of its 4.000% Notes due 2029."
    assert await _write("What notes did Apple issue in November 2026?", [EXHIBITS, notes]) == f"{notes} [2]"


async def test_stub_writer_keeps_a_name_with_an_initial_whole_and_drops_the_list_marker():
    said = (
        "On November 4, 2026, Emma N. Walmsley, a member of the Board of Directors of Microsoft Corporation, "
        "informed the Company of her decision not to stand for re-election."
    )
    chunk = f"Item 5.02. Departure of Directors or Certain Officers. (b) {said} Ms. Walmsley will serve until then."
    assert await _write("Which Microsoft director is not standing for re-election?", [chunk]) == f"{said} [1]"


def test_years_and_filler_words_are_not_matching_terms():
    """Found live: re-asking the net-income comparison as a reader without the annual report quoted a sentence
    about notes because it shared "2024" and "2026"; "How many employees..." abstained because "many" had to match."""
    from finance_agents.gateway.offline_writer import write_extractive

    def prompt(question: str, evidence: str) -> str:
        return f"QUESTION: {question}\n\nEVIDENCE:\n[1] {evidence}"

    notes = (
        "The Notes are being issued pursuant to an indenture, dated as of November 1, 2024, together with the "
        "officer's certificate, dated November 9, 2026."
    )
    question = "How did Apple's net income change from fiscal 2024 to fiscal 2026?"
    assert write_extractive(prompt(question, notes)) == ABSTAIN_TEXT
    staff = "As of September 26, 2026, the Company had approximately 167,000 full-time equivalent employees."
    assert "167,000" in write_extractive(prompt("How many employees does Apple have?", staff))
