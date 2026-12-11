"""Filing assistant grounding: cited answers, verification, abstention and model-failure paths."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

import pytest
from filing_helpers import ALICE, BOB, CHUNKS, DOC, wired
from finance_agents.contracts import ModelRole
from finance_agents.filing_assistant import wiring
from finance_agents.filing_assistant.agents import Judge, Writer
from finance_agents.filing_assistant.answer import ABSTAIN_MESSAGES
from finance_agents.filing_assistant.service import run_turn, stream_turn
from finance_agents.gateway import ABSTAIN_TEXT
from finance_agents.interfaces import ModelCallFailed, ModelRefused


async def test_alice_lookup_turn_is_cited_and_grounded(wired):
    ans = await run_turn(ALICE, "What did AAPL say about net sales in 2023?", "t-alice")
    assert ans.abstained is False and len(ans.citations) >= 1
    assert ans.citations[0].document_id == DOC and ans.citations[0].chunk_id == CHUNKS[0].id
    assert ans.verification is not None and ans.verification.grounded is True
    assert "[1]" in ans.text
    kinds = [k for k, _, _ in wired["events"]]
    assert kinds.count("answer") == 1
    answer_audit = next(p for k, p, _ in wired["events"] if k == "answer")
    assert answer_audit["model"] == "offline-stub" and len(answer_audit["citations"]) >= 1
    assert "latency_ms" in answer_audit and ans.reason == answer_audit["reason"] == "answered"


async def test_zero_authorized_chunks_abstains_without_calling_the_model(wired):
    events = [e async for e in stream_turn(BOB, "What did AAPL say about net sales?", "t-bob")]
    assert events[-1].type == "answer" and events[-1].data["abstained"] is True
    assert events[-1].data["reason"] == "no_relevant_evidence" and events[-1].data["citations"] == []
    assert events[-1].data["text"] == "None of the documents you are allowed to read answer that question."
    assert wired["retriever"].calls == 1 and wired["gateway"].completions == 0
    retrieval = next(e for e in events if e.type == "retrieval")
    assert retrieval.data["candidate_count"] == 0 and retrieval.data["chunks"] == []
    assert [e.type for e in events][:2] == ["status", "policy"]


async def test_ungrounded_draft_is_regenerated_then_abstains(wired, monkeypatch):
    gw = wired["gateway"]
    real = gw.complete

    async def lying(role, system, messages, **kw):
        text, usage = await real(role, system, messages, **kw)
        return (text + " Apple also bought a bank. [1]", usage) if role.value == "generate" else (text, usage)

    monkeypatch.setattr(gw, "complete", lying)
    ans = await run_turn(ALICE, "What did AAPL say about net sales?", "t-lie")
    assert ans.abstained is True and ans.verification is not None and ans.verification.grounded is False
    assert "Apple also bought a bank." in ans.verification.unsupported_claims
    abstain_audit = next(p for k, p, _ in wired["events"] if k == "answer")
    assert abstain_audit["reason"] == ans.reason == "not_grounded"
    assert ans.text == "A draft answer was written but failed verification against the evidence, so it was withheld."


async def test_verification_does_not_carry_into_the_next_turn(wired, monkeypatch):
    """Audit #7: turn 1 abstains with unsupported claims; turn 2 on the same thread starts clean."""
    gw = wired["gateway"]
    real = gw.complete
    systems: list[str] = []

    async def lying(role, system, messages, **kw):
        systems.append(system)
        text, usage = await real(role, system, messages, **kw)
        return (text + " Apple also bought a bank. [1]", usage) if role.value == "generate" else (text, usage)

    monkeypatch.setattr(gw, "complete", lying)
    first = await run_turn(ALICE, "What did AAPL say about net sales?", "t-carry")
    assert first.abstained and first.verification.unsupported_claims
    monkeypatch.setattr(gw, "complete", real)
    systems.clear()

    async def spy(role, system, messages, **kw):
        systems.append(system)
        return await real(role, system, messages, **kw)

    monkeypatch.setattr(gw, "complete", spy)
    second = await run_turn(ALICE, "What did AAPL say about net sales?", "t-carry")
    assert second.abstained is False and second.verification.grounded is True
    assert not any("drop them" in s for s in systems)


async def test_judge_uses_the_verify_role(wired, monkeypatch):
    gw = wired["gateway"]
    real = gw.complete
    roles: list = []

    async def spy(role, system, messages, **kw):
        roles.append((role, system))
        return await real(role, system, messages, **kw)

    monkeypatch.setattr(gw, "complete", spy)
    await run_turn(ALICE, "What did AAPL say about net sales?", "t-judge")
    assert [r for r, _ in roles] == [ModelRole.generate, ModelRole.verify]
    assert roles[0][1] == Writer.SYSTEM and roles[1][1] == Judge.SYSTEM
    assert Judge.kind == "model" and Writer.kind == "model"


async def test_unreadable_verifier_output_fails_verification(wired, monkeypatch):
    """The Judge never passes a draft it could not check: garbage from the verify model is grounded=False."""
    gw = wired["gateway"]
    real = gw.complete

    async def garbage(role, system, messages, **kw):
        text, usage = await real(role, system, messages, **kw)
        return ("not json at all", usage) if role.value == "verify" else (text, usage)

    monkeypatch.setattr(gw, "complete", garbage)
    ans = await run_turn(ALICE, "What did AAPL say about net sales?", "t-garbage")
    assert ans.abstained is True and ans.verification is not None and ans.verification.grounded is False
    assert any("unreadable" in c for c in ans.verification.unsupported_claims)


async def test_token_budget_exceeded_ends_the_stream_with_an_error_event(wired, monkeypatch):
    monkeypatch.setattr(wiring.settings, "hr_turn_token_budget", 1)
    events = [e async for e in stream_turn(ALICE, "What did AAPL say about net sales?", "t-tokens")]
    assert events[-1].type == "error" and events[-1].data["code"] == "budget_exceeded"
    assert not any(e.type == "answer" for e in events)


async def test_writer_sentinel_means_no_relevant_evidence(wired):
    """Evidence came back but none of it is about the question: the Writer says so, the reader gets the reason."""
    ans = await run_turn(ALICE, "Which director plans to retire?", "t-irrelevant")
    assert wired["retriever"].calls == 1 and wired["gateway"].completions == 1
    assert ans.abstained and ans.reason == "no_relevant_evidence"
    assert ans.text == ABSTAIN_MESSAGES["no_relevant_evidence"] != ABSTAIN_TEXT


@pytest.mark.parametrize("role", [ModelRole.generate, ModelRole.verify])
async def test_model_refusal_abstains_with_model_declined(wired, monkeypatch, role):
    real = wired["gateway"].complete

    async def refusing(r, system, messages, **kw):
        if r == role:
            raise ModelRefused("stopReason refusal")
        return await real(r, system, messages, **kw)

    monkeypatch.setattr(wired["gateway"], "complete", refusing)
    ans = await run_turn(ALICE, "What did AAPL say about net sales?", f"t-declined-{role.value}")
    assert ans.abstained and ans.reason == "model_declined"
    assert ans.text == "The model declined to answer this request."


async def test_a_failed_model_call_ends_the_turn_with_an_error_event(wired, monkeypatch):
    async def down(role, system, messages, **kw):
        raise ModelCallFailed("Bedrock generate call failed (AccessDeniedException) for model us.x: no", "AccessDenied")

    monkeypatch.setattr(wired["gateway"], "complete", down)
    events = [e async for e in stream_turn(ALICE, "What did AAPL say about net sales?", "t-model-down")]
    assert events[-1].type == "error" and not any(e.type == "answer" for e in events)
    assert events[-1].data == {"code": "model_call_failed", "message": "The language model could not be reached."}


async def test_a_gateway_fallback_is_named_in_the_status_message(wired, monkeypatch):
    """No silent stubs: a gateway that answered from the heuristic after a model error says so on the timeline."""
    from finance_agents.gateway import note

    real_understand, real_plan = wired["gateway"].understand, wired["gateway"].plan

    async def understand(question):
        note("classifier call failed (ThrottlingException); used the deterministic fallback")
        return await real_understand(question)

    async def plan(question, understood, tools):
        note("planner call failed (AccessDeniedException); used the deterministic fallback")
        return await real_plan(question, understood, tools)

    monkeypatch.setattr(wired["gateway"], "understand", understand)
    monkeypatch.setattr(wired["gateway"], "plan", plan)
    events = [e async for e in stream_turn(ALICE, "What did AAPL say about net sales?", "t-fallback")]
    messages = {e.data["node"]: e.data["message"] for e in events if e.type == "status"}
    assert messages["understand"].endswith(
        "; classifier call failed (ThrottlingException); used the deterministic fallback"
    )
    assert messages["plan"].endswith("; planner call failed (AccessDeniedException); used the deterministic fallback")
    assert "fallback" not in messages["act"] and events[-1].data["reason"] == "answered"
