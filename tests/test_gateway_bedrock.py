"""The Bedrock adapter against a stubbed client: tool use, model ids, refusals, failures and fallbacks."""

from __future__ import annotations

import pytest
from botocore.exceptions import ClientError
from finance_agents.config import Settings
from finance_agents.contracts import ModelRole, QueryIntent
from finance_agents.gateway import take_notes
from finance_agents.gateway.bedrock import BedrockGateway
from finance_agents.interfaces import ModelCallFailed, ModelRefused
from gateway_helpers import ALL
from gateway_helpers import plan as _plan


class _Converse:
    def __init__(self, response):
        self.response, self.kwargs = response, None

    def converse(self, **kwargs):
        self.kwargs = kwargs
        return self.response


async def test_bedrock_parses_tool_use_blocks():
    client = _Converse(
        {
            "stopReason": "tool_use",
            "output": {
                "message": {
                    "content": [
                        {"text": "Let me look that up."},
                        {
                            "toolUse": {
                                "toolUseId": "1",
                                "name": "facts_sql",
                                "input": {"entity": "AAPL", "concept": "Revenues"},
                            }
                        },
                        {"toolUse": {"toolUseId": "2", "name": "search_documents", "input": {"query": "AAPL revenue"}}},
                        {"toolUse": {"toolUseId": "3", "name": "delete_everything", "input": {}}},
                    ]
                }
            },
        }
    )
    calls = await _plan(BedrockGateway(client=client), "What was AAPL revenue in 2023?", ALL)
    assert [(c.tool, c.arguments) for c in calls] == [
        ("facts_sql", {"entity": "AAPL", "concept": "Revenues"}),
        ("search_documents", {"query": "AAPL revenue"}),
    ]
    sent = client.kwargs["toolConfig"]["tools"]
    assert [t["toolSpec"]["name"] for t in sent] == ["search_documents", "facts_sql", "create_ticket"]
    assert sent[0]["toolSpec"]["inputSchema"] == {"json": {"type": "object"}}


async def test_bedrock_end_turn_without_tool_use_plans_nothing():
    client = _Converse({"stopReason": "end_turn", "output": {"message": {"content": [{"text": "No tool needed."}]}}})
    assert await _plan(BedrockGateway(client=client), "hello?", ALL) == []
    assert await _plan(BedrockGateway(client=client), "hello?", []) == []  # no tools offered -> no model call


# ---------- the Bedrock adapter (docs/CONTRACTS.md "Bedrock models") ----------
class _Raises:
    def __init__(self, code: str):
        self.code = code

    def converse(self, **kwargs):
        raise ClientError({"Error": {"Code": self.code, "Message": "no"}}, "Converse")


def _reply(parts, stop="end_turn"):
    return {
        "stopReason": stop,
        "output": {"message": {"content": parts}},
        "usage": {"inputTokens": 3, "outputTokens": 5},
    }


def test_default_models_are_the_inference_profile_ids():
    fresh = Settings(_env_file=None)
    assert fresh.bedrock_generation_model == "us.anthropic.claude-sonnet-5-5"
    assert fresh.bedrock_verifier_model == "us.anthropic.claude-haiku-5-5"


@pytest.mark.parametrize(
    "role, cap, model",
    [
        (ModelRole.generate, 8000, "us.anthropic.claude-sonnet-5-5"),
        (ModelRole.verify, 4000, "us.anthropic.claude-haiku-5-5"),
        (ModelRole.understand, 2000, "us.anthropic.claude-haiku-5-5"),
    ],
)
async def test_bedrock_complete_sends_no_temperature_and_reads_text_parts_only(monkeypatch, role, cap, model):
    monkeypatch.setattr(
        "finance_agents.gateway.bedrock.settings.bedrock_generation_model", "us.anthropic.claude-sonnet-5-5"
    )
    monkeypatch.setattr(
        "finance_agents.gateway.bedrock.settings.bedrock_verifier_model", "us.anthropic.claude-haiku-5-5"
    )
    client = _Converse(
        _reply(
            [
                {"reasoningContent": {"reasoningText": {"text": "thinking it over", "signature": "s"}}},
                {"text": "Revenue grew. "},
                {"reasoningContent": {"redactedContent": b"x"}},
                {"text": "[1]"},
            ]
        )
    )
    text, usage = await BedrockGateway(client=client).complete(
        role, "sys", [{"role": "user", "content": "q"}], max_tokens=300
    )
    assert text == "Revenue grew. [1]" and usage.model == model and usage.output_tokens == 5
    assert client.kwargs["modelId"] == model  # the inference profile id, as configured
    assert client.kwargs["inferenceConfig"] == {"maxTokens": cap}  # no temperature, no top_p; room for thinking


@pytest.mark.parametrize("stop", ["refusal", "content_filtered", "guardrail_intervened"])
async def test_bedrock_refusal_raises_model_refused(stop):
    client = _Converse(_reply([{"text": "I can't help with that."}], stop))
    with pytest.raises(ModelRefused):
        await BedrockGateway(client=client).complete(ModelRole.generate, "sys", [{"role": "user", "content": "q"}])


async def test_bedrock_generate_failure_names_the_aws_error_code_and_the_model():
    gw = BedrockGateway(client=_Raises("AccessDeniedException"))
    with pytest.raises(ModelCallFailed) as err:
        await gw.complete(ModelRole.generate, "sys", [{"role": "user", "content": "q"}])
    assert err.value.code == "AccessDeniedException"
    assert "AccessDeniedException" in str(err.value) and gw.models[ModelRole.generate] in str(err.value)


async def test_bedrock_understand_and_plan_fall_back_out_loud():
    gw = BedrockGateway(client=_Raises("ThrottlingException"))
    take_notes()
    understood = await gw.understand("What was AAPL revenue in 2023?")
    assert understood.intent == QueryIntent.numeric  # the heuristic's answer
    assert take_notes() == ["classifier call failed (ThrottlingException); used the deterministic fallback"]
    calls = await gw.plan("What was AAPL revenue in 2023?", understood, ALL)
    assert [c.tool for c in calls] == ["facts_sql", "search_documents"]
    assert take_notes() == ["planner call failed (ThrottlingException); used the deterministic fallback"]
    assert take_notes() == []


async def test_bedrock_plan_reads_tool_use_after_reasoning_whatever_the_stop_reason():
    client = _Converse(
        _reply(
            [
                {"reasoningContent": {"reasoningText": {"text": "a figure: facts", "signature": "s"}}},
                {
                    "toolUse": {
                        "toolUseId": "1",
                        "name": "facts_sql",
                        "input": {"entity": "AAPL", "concept": "Revenues"},
                    }
                },
            ],
            stop="end_turn",
        )
    )
    calls = await _plan(BedrockGateway(client=client), "What was AAPL revenue in 2023?", ALL)
    assert [c.tool for c in calls] == ["facts_sql"]
    assert client.kwargs["inferenceConfig"] == {"maxTokens": 4000}
    assert client.kwargs["modelId"] == BedrockGateway().models[ModelRole.generate]
