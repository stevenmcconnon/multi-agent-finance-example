"""The Anthropic adapter's request and response handling, with a stub client: no network, no key."""

from __future__ import annotations

from types import SimpleNamespace as NS

import pytest
from finance_agents.config import settings
from finance_agents.contracts import ModelRole, ToolSpec
from finance_agents.gateway import get_gateway
from finance_agents.gateway.anthropic_direct import AnthropicGateway
from finance_agents.gateway.offline_understanding import understand_heuristic
from finance_agents.interfaces import ModelCallFailed, ModelRefused


class _Messages:
    def __init__(self, reply=None, error: Exception | None = None):
        self.calls: list[dict] = []
        self.reply, self.error = reply, error

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.reply


def _reply(*blocks, stop="end_turn"):
    return NS(content=list(blocks), stop_reason=stop, usage=NS(input_tokens=11, output_tokens=7))


def _gw(reply=None, error=None) -> tuple[AnthropicGateway, _Messages]:
    messages = _Messages(reply, error)
    return AnthropicGateway(client=NS(messages=messages)), messages


@pytest.fixture(autouse=True)
def two_models(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_generation_model", "large-model")
    monkeypatch.setattr(settings, "anthropic_verifier_model", "small-model")


def test_the_backend_name_selects_this_adapter():
    gateway = get_gateway("anthropic")
    assert isinstance(gateway, AnthropicGateway)


async def test_complete_reads_text_blocks_only_and_reports_usage():
    gw, messages = _gw(_reply(NS(type="thinking", thinking=""), NS(type="text", text="hello")))
    text, used = await gw.complete(ModelRole.generate, "sys", [{"role": "user", "content": "q"}])
    assert text == "hello"
    assert (used.input_tokens, used.output_tokens, used.model) == (11, 7, "large-model")
    sent = messages.calls[0]
    assert sent["model"] == "large-model" and sent["system"] == "sys"
    assert sent["max_tokens"] >= 8000  # room for thinking, as on Bedrock
    assert "temperature" not in sent and "top_p" not in sent


async def test_verify_and_understand_run_on_the_small_model_and_plan_on_the_large_one():
    gw, messages = _gw(_reply(NS(type="text", text="{}")))
    await gw.complete(ModelRole.verify, "s", [{"role": "user", "content": "x"}])
    await gw.understand("hello")
    tool = ToolSpec(name="facts_sql", description="d", input_schema={"type": "object"})
    await gw.plan("q", understand_heuristic("q"), [tool])
    assert [c["model"] for c in messages.calls] == ["small-model", "small-model", "large-model"]


async def test_a_refusal_raises_and_never_returns_text():
    gw, _ = _gw(_reply(NS(type="text", text="partial"), stop="refusal"))
    with pytest.raises(ModelRefused):
        await gw.complete(ModelRole.generate, "s", [{"role": "user", "content": "x"}])


async def test_a_failed_call_raises_with_the_error_name_and_model():
    gw, _ = _gw(error=TimeoutError("slow"))
    with pytest.raises(ModelCallFailed) as caught:
        await gw.complete(ModelRole.generate, "s", [{"role": "user", "content": "x"}])
    assert caught.value.code == "TimeoutError" and "large-model" in str(caught.value)


async def test_plan_keeps_offered_tools_and_drops_an_invented_one():
    tool = ToolSpec(name="facts_sql", description="d", input_schema={"type": "object"})
    gw, messages = _gw(
        _reply(
            NS(type="text", text="I will look that up."),
            NS(type="tool_use", name="facts_sql", input={"concept": "Revenues"}),
            NS(type="tool_use", name="wire_money", input={}),
        )
    )
    calls = await gw.plan("q", understand_heuristic("q"), [tool])
    assert [(c.tool, c.arguments) for c in calls] == [("facts_sql", {"concept": "Revenues"})]
    assert messages.calls[0]["tools"] == [{"name": "facts_sql", "description": "d", "input_schema": {"type": "object"}}]


async def test_plan_with_no_tools_makes_no_call_and_an_outage_falls_back_with_a_note():
    gw, messages = _gw(error=RuntimeError("down"))
    assert await gw.plan("q", understand_heuristic("q"), []) == []
    assert messages.calls == []
    understood = await gw.understand("What was revenue?")
    assert understood.original == "What was revenue?"  # the heuristic answered
