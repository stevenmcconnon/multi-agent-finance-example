"""Filing assistant graph routing: which tool and fact path each question takes, offline."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

from datetime import date

import pytest
from filing_helpers import ALICE, BOB, CHUNKS, DOC, wired
from finance_agents.contracts import ToolCall
from finance_agents.filing_assistant import evidence as evidence_mod
from finance_agents.filing_assistant import graph, wiring
from finance_agents.filing_assistant.agents import Researcher
from finance_agents.filing_assistant.answer import ABSTAIN_MESSAGES
from finance_agents.filing_assistant.service import run_turn, stream_turn
from finance_agents.harness.registry import ToolRegistry
from finance_agents.harness.tools import FactsSqlTool, SearchDocumentsTool
from langgraph.checkpoint.memory import MemorySaver


async def test_out_of_scope_abstains_before_retrieval(wired):
    ans = await run_turn(ALICE, "hello there", "t-oos")
    assert ans.abstained is True and wired["retriever"].calls == 0
    assert ans.reason == "out_of_scope" and ans.text == ABSTAIN_MESSAGES["out_of_scope"]


async def test_numeric_question_routes_through_facts(wired):
    events = [e async for e in stream_turn(ALICE, "What was AAPL revenue in 2023?", "t-num")]
    tools = [e.data["tool"] for e in events if e.type == "tool"]
    assert tools == ["facts_sql"] and wired["retriever"].calls == 0  # facts answered it: no document search
    assert wired["facts"].calls == [("AAPL", "Revenues")]
    assert events[-1].type == "answer" and events[-1].data["reason"] == "answered"
    line = (
        "AAPL revenue for the fiscal year ended 2023-09-30: "
        "$383.29 billion (USD 383,285,000,000; XBRL concept Revenues)."
    )
    assert events[-1].data["text"] == f"{line} [1]"
    assert [c["snippet"] for c in events[-1].data["citations"]] == [line]


async def test_numeric_question_with_no_facts_falls_back_to_the_document_search(wired):
    wired["facts"].rows = []
    events = [e async for e in stream_turn(ALICE, "What were AAPL net sales in 2023?", "t-num-fallback")]
    assert [e.data["tool"] for e in events if e.type == "tool"] == ["facts_sql", "search_documents"]
    assert events[-1].data["reason"] == "answered" and events[-1].data["citations"][0]["chunk_id"] == str(CHUNKS[0].id)


async def test_two_named_years_are_filtered_and_the_change_comes_from_the_calculator(wired):
    wired["facts"].rows = [
        (date(2024, 9, 28), 93_736_000_000),
        (date(2025, 9, 27), 112_010_000_000),
        (date(2026, 9, 26), 132_175_000_000),
        (date(2026, 9, 26), 132_175_000_000),  # the same fact reported twice
    ]
    question = "How did Apple's net income change from fiscal 2024 to fiscal 2026?"
    events = [e async for e in stream_turn(ALICE, question, "t-compare")]
    tools = [(e.data["tool"], e.data["ok"]) for e in events if e.type == "tool"]
    assert tools == [("facts_sql", True), ("calculator", True), ("calculator", True)]
    text = events[-1].data["text"]
    assert "2025-09-27" not in text and text.count("XBRL concept NetIncomeLoss") == 2
    assert (
        "Change in AAPL net income from the fiscal year ended 2024-09-28 to 2026-09-26: "
        "+$38.44 billion (+41.0%), computed by the calculator tool. [3]"
    ) in text
    assert events[-1].data["reason"] == "answered" and events[-1].data["verification"]["grounded"] is True
    # each source is labelled with its own period, never the filing's fiscal year; the change with what made it
    assert [c["section"] for c in events[-1].data["citations"]] == [
        "XBRL fact NetIncomeLoss, period ended 2024-09-28",
        "XBRL fact NetIncomeLoss, period ended 2026-09-26",
        "Calculator: derived from the two facts above",
    ]
    calc_audits = [p for k, p, _ in wired["events"] if k == "tool.call" and p["tool"] == "calculator"]
    assert len(calc_audits) == 2  # through the door: audited and charged


@pytest.mark.parametrize(
    "before, after, change",
    [
        (0, 100, "+$100.00 (percentage change is undefined from zero)"),
        (0, -40, "-$40.00 (percentage change is undefined from zero)"),
    ],
)
async def test_a_comparison_from_zero_keeps_the_difference_and_says_the_percentage_is_undefined(
    wired, before, after, change
):
    wired["facts"].rows = [(date(2025, 9, 27), before), (date(2026, 9, 26), after)]
    events = [e async for e in stream_turn(ALICE, "How did AAPL net income change from 2025 to 2026?", "t-zero")]
    tools = [(e.data["tool"], e.data["ok"]) for e in events if e.type == "tool"]
    assert tools == [("facts_sql", True), ("calculator", True)]  # one call: the percentage is never requested
    assert f"{change}, computed by the calculator tool." in events[-1].data["text"]
    assert events[-1].data["reason"] == "answered"


THREE_YEARS = [(date(2024, 9, 28), 391_035_000_000), (date(2026, 9, 26), 478_834_000_000), (date(2025, 9, 27), 1)]


@pytest.mark.parametrize(
    "question, lines",
    [
        ("What was Apple's revenue?", ["AAPL revenue for the fiscal year ended 2026-09-26"]),
        ("How did Apple's revenue grow?", ["AAPL revenue for the fiscal year ended 2026-09-26"]),
        (
            "Compare Apple and Microsoft revenue",
            ["AAPL revenue for the fiscal year ended 2026-09-26", "MSFT revenue for the fiscal year ended 2026-09-26"],
        ),
    ],
)
async def test_no_year_named_keeps_only_the_latest_period_and_runs_no_calculator(wired, question, lines):
    wired["facts"].rows = THREE_YEARS
    events = [e async for e in stream_turn(ALICE, question, f"t-latest-{len(question)}")]
    assert {e.data["tool"] for e in events if e.type == "tool"} == {"facts_sql"}
    assert [c["snippet"].split(":")[0] for c in events[-1].data["citations"]] == lines


def test_latest_period_is_per_entity_and_concept_with_both_revenue_concepts_as_one():
    def fact(entity, concept, end):
        return {"entity": entity, "concept": concept, "period_end": end, "value": 1}

    facts = [
        fact("AAPL", "Revenues", "2024-09-28"),
        fact("AAPL", "RevenueFromContractWithCustomerExcludingAssessedTax", "2026-09-26"),
        fact("AAPL", "NetIncomeLoss", "2025-09-27"),
        fact("MSFT", "Revenues", "2026-06-30"),
    ]
    assert Researcher._select(facts, None) == facts[1:]
    balance = {**fact("AAPL", "Assets", "2026-09-26"), "unit": "USD", "document_id": DOC}  # an instant: no start
    assert evidence_mod.evidence({"facts": [balance]})[0][1].section == "XBRL fact Assets, as of 2026-09-26"  # type: ignore[typeddict-item]
    assert Researcher._select(facts, "2024") == facts[:1]  # a named year still filters
    assert Researcher._select(facts, "1999") == facts  # and a year no fact has changes nothing


async def test_two_periods_without_a_comparison_question_get_no_change_line(wired):
    wired["facts"].rows = [(date(2024, 9, 28), 1_000_000), (date(2026, 9, 26), 2_000_000)]
    events = [e async for e in stream_turn(ALICE, "What was AAPL revenue in 2019?", "t-no-compare")]
    assert [e.data["tool"] for e in events if e.type == "tool"] == ["facts_sql"]  # numeric intent: no calculator
    assert events[-1].data["text"].count("XBRL concept") == 2 and "Change in" not in events[-1].data["text"]


async def test_change_line_is_skipped_when_the_role_may_not_use_the_calculator(wired):
    wired["facts"].rows = [(date(2024, 9, 28), 1_000_000), (date(2026, 9, 26), 2_000_000)]
    registry = ToolRegistry([SearchDocumentsTool(wired["retriever"]), FactsSqlTool(wired["facts"])])
    wiring.configure(gateway=wired["gateway"], registry=registry, checkpointer=MemorySaver())
    events = [e async for e in stream_turn(ALICE, "How did AAPL revenue change from 2024 to 2026?", "t-no-calc")]
    assert [e.data["tool"] for e in events if e.type == "tool"] == ["facts_sql"]
    assert "Change in" not in events[-1].data["text"] and events[-1].data["reason"] == "answered"


async def test_viewer_is_never_offered_facts_sql_but_still_answers_from_docs(wired):
    events = [e async for e in stream_turn(BOB, "What was AAPL revenue in 2023?", "t-num-bob")]
    plan_ev = next(e for e in events if e.type == "status" and e.data["node"] == "plan")
    assert "facts_sql" not in plan_ev.data["message"] and "search_documents" in plan_ev.data["message"]
    assert [e.data["tool"] for e in events if e.type == "tool"] == ["search_documents"]
    assert wired["facts"].calls == [] and events[-1].type == "answer"


async def test_planned_tool_outside_the_principals_registry_is_refused_by_cedar(wired, monkeypatch):
    """Defence in depth: a model that ignores the offered list still cannot run the tool (run_tool's Cedar check)."""

    async def rogue(question, understood, tools):
        assert "facts_sql" not in {t.name for t in tools}
        return [ToolCall(tool="facts_sql", arguments={"entity": "AAPL", "concept": "Revenues"})]

    monkeypatch.setattr(wired["gateway"], "plan", rogue)
    events = [e async for e in stream_turn(BOB, "What was AAPL revenue in 2023?", "t-rogue")]
    facts_ev = next(e for e in events if e.type == "tool" and e.data["tool"] == "facts_sql")
    assert facts_ev.data["ok"] is False and facts_ev.data["error"] == "forbidden"
    assert wired["facts"].calls == []
    assert events[-1].type == "answer"  # the retrieval fallback still ran


async def test_lookup_with_an_empty_plan_still_searches_once(wired, monkeypatch):
    async def nothing(question, understood, tools):
        return []

    monkeypatch.setattr(wired["gateway"], "plan", nothing)
    ans = await run_turn(ALICE, "What did AAPL say about net sales?", "t-empty-plan")
    assert wired["retriever"].calls == 1 and ans.abstained is False


async def test_more_planned_facts_than_budget_is_capped_not_an_error(wired, monkeypatch):
    """Audit #13: 4 entities x 2 concepts = 8 facts calls + the search > budget 8; act trims facts and answers."""
    monkeypatch.setattr(wiring.settings, "hr_turn_tool_call_budget", 8)
    events = [
        e async for e in stream_turn(ALICE, "What was AAPL MSFT AMZN GOOGL revenue and net income in 2023?", "t-cap")
    ]
    assert not any(e.type == "error" for e in events)
    assert events[-1].type == "answer" and events[-1].data["abstained"] is False
    tools = [e.data["tool"] for e in events if e.type == "tool"]
    assert tools.count("facts_sql") == 7 and tools.count("search_documents") == 0  # facts found: search skipped


async def test_alice_turn_names_the_agent_and_kind_on_every_status_event(wired):
    events = [e async for e in stream_turn(ALICE, "What did AAPL say about net sales in 2023?", "t-team")]
    statuses = [e.data for e in events if e.type == "status"]
    assert all({"node", "agent", "kind", "message"} <= set(s) for s in statuses)
    assert [(s["agent"], s["kind"]) for s in statuses] == [
        ("Planner", "model"),
        ("Planner", "model"),
        ("Researcher", "deterministic"),
        ("Writer", "model"),
        ("Judge", "model"),
    ]
    assert [s["node"] for s in statuses] == ["understand", "plan", "act", "generate", "verify"]
    assert [e.type for e in events].count("policy") == 1  # the Guard's one row


async def test_researcher_never_calls_the_gateway(wired, monkeypatch):
    """The act node is deterministic: with the model dead it still runs every planned tool."""
    gw = wired["gateway"]

    async def dead(*a, **kw):
        raise AssertionError("the Researcher reached the model")

    events: list = []
    real_act = graph.act

    async def act_with_dead_model(state):
        monkeypatch.setattr(gw, "complete", dead)
        try:
            return await real_act(state)
        finally:
            monkeypatch.setattr(gw, "complete", type(gw).complete.__get__(gw))

    monkeypatch.setattr(graph, "act", act_with_dead_model)
    wiring.configure(gateway=gw, registry=wiring._reg(), checkpointer=MemorySaver())  # recompile with the wrapped node
    events = [e async for e in stream_turn(ALICE, "What was AAPL revenue in 2023?", "t-no-model")]
    assert [e.data["tool"] for e in events if e.type == "tool"] == ["facts_sql"]
    assert next(e for e in events if e.type == "status" and e.data["node"] == "act").data["agent"] == "Researcher"
    assert events[-1].type == "answer" and events[-1].data["abstained"] is False


async def test_more_planned_calculations_than_budget_is_capped_not_an_error(wired, monkeypatch):
    """A plan of 8 read tools plus the forced search is 9 > budget 8: act drops the last non-search call."""
    monkeypatch.setattr(wiring.settings, "hr_turn_tool_call_budget", 8)

    async def eight(question, understood, tools):
        return [ToolCall(tool="calculator", arguments={"expression": f"{i}+1"}) for i in range(8)]

    monkeypatch.setattr(wired["gateway"], "plan", eight)
    events = [e async for e in stream_turn(ALICE, "What did AAPL say about net sales?", "t-cap-calc")]
    assert not any(e.type == "error" for e in events)
    tools = [e.data["tool"] for e in events if e.type == "tool"]
    assert tools.count("calculator") == 7 and tools.count("search_documents") == 1
    assert events[-1].type == "answer" and events[-1].data["abstained"] is False
