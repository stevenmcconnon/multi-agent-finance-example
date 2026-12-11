"""AnthropicGateway: the same four gateway methods as BedrockGateway, over the Anthropic Messages API directly.

Owns the request and response shapes of the `anthropic` SDK and nothing else: prompts, output caps and the
deterministic fallbacks are BedrockGateway's, imported, so the two adapters cannot drift apart. Only this module
imports `anthropic`. The key is ANTHROPIC_API_KEY in the environment, read by the SDK.

Same model rules as gateway/bedrock.py: no `temperature`/`top_p`, thinking left on (so every cap leaves room for
it), replies read from `text` blocks only. The model ids come from gateway/routes.py with vendor "anthropic".

In production: one vendor path (Bedrock, with Bedrock Guardrails on every call and AWS identity instead of a key).
In this demo: this second adapter exists so the close can be run against a real model where the AWS account has no
Bedrock model access, because a live run is evidence the offline stub cannot give. Bedrock Guardrails do not apply
on this path; the code guardrails (input scan, number gate, verifier, output check) still do.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from ..contracts import ModelRole, ModelUsage, ToolCall, ToolSpec, UnderstoodQuery
from ..interfaces import ModelCallFailed, ModelRefused
from ..observability import usage
from . import note
from .bedrock import MAX_TOKENS, PLAN_MAX_TOKENS, PLAN_SYSTEM, UNDERSTAND_SYSTEM
from .offline_understanding import plan_heuristic, understand_heuristic
from .protocol import extract_json
from .routes import model_for

log = logging.getLogger(__name__)

VENDOR = "anthropic"


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def error_code(exc: BaseException) -> str:
    """The SDK's typed error name (AuthenticationError, RateLimitError, ...), which is what an operator searches."""
    return exc.code if isinstance(exc, ModelCallFailed) else type(exc).__name__


def _text(resp: Any) -> str:
    return "".join(block.text for block in resp.content if block.type == "text")


class AnthropicGateway:
    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    @property
    def models(self) -> dict[ModelRole, str]:
        return {role: model_for(role.value, VENDOR) for role in ModelRole}

    def _sdk(self) -> Any:
        if self._client is None:
            import anthropic

            self._client = anthropic.AsyncAnthropic()
        return self._client

    async def complete(
        self,
        role: ModelRole,
        system: str,
        messages: list[dict],
        *,
        max_tokens: int = 1024,
        json_schema: dict | None = None,
    ) -> tuple[str, ModelUsage]:
        """Raises ModelCallFailed (naming the SDK error and the model id) when the call fails and ModelRefused when
        the model declines; never returns a stand-in answer."""
        if json_schema is not None:
            import json

            system += "\nRespond with JSON only, matching this schema:\n" + json.dumps(json_schema)
        model = model_for(role.value, VENDOR)
        started = time.perf_counter()
        try:
            resp = await self._sdk().messages.create(
                model=model,
                max_tokens=max(max_tokens, MAX_TOKENS[role]),
                system=system,
                messages=[{"role": m["role"], "content": str(m["content"])} for m in messages],
            )
        except Exception as exc:
            code = error_code(exc)
            await usage.record_call(role.value, model, latency_ms=_ms(started), outcome="error")
            raise ModelCallFailed(
                f"Anthropic {role.value} call failed ({code}) for model {model}: {exc}", code
            ) from exc
        used = ModelUsage(
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
            model=model,
            latency_ms=_ms(started),
        )
        refused = resp.stop_reason == "refusal"
        await usage.record_call(
            role.value, model, used.input_tokens, used.output_tokens, used.latency_ms, "refused" if refused else "ok"
        )
        if refused:
            raise ModelRefused(f"{model} declined to answer (stop_reason refusal)")
        return _text(resp), used

    async def plan(self, question: str, understood: UnderstoodQuery, tools: list[ToolSpec]) -> list[ToolCall]:
        if not tools:
            return []
        prompt = f"QUESTION: {question}\nUNDERSTOOD: {understood.model_dump_json()}"
        offered = {t.name for t in tools}
        model, started = model_for("plan", VENDOR), time.perf_counter()
        try:
            resp = await self._sdk().messages.create(
                model=model,
                max_tokens=PLAN_MAX_TOKENS,
                system=PLAN_SYSTEM,
                messages=[{"role": "user", "content": prompt}],
                tools=[{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools],
            )
        except Exception as exc:  # a planner outage must not kill the turn; the heuristic is the floor, and says so
            log.warning("anthropic plan failed, using heuristic: %s", exc)
            await usage.record_call("plan", model, latency_ms=_ms(started), outcome="error")
            note(f"planner call failed ({error_code(exc)}); used the deterministic fallback")
            return plan_heuristic(question, understood, tools)
        await usage.record_call("plan", model, resp.usage.input_tokens, resp.usage.output_tokens, _ms(started))
        # A tool name the model invented is dropped here; Cedar guards the rest.
        return [
            ToolCall(tool=block.name, arguments=dict(block.input or {}))
            for block in resp.content
            if block.type == "tool_use" and block.name in offered
        ]

    async def understand(self, question: str) -> UnderstoodQuery:
        try:
            text, _ = await self.complete(
                ModelRole.understand, UNDERSTAND_SYSTEM, [{"role": "user", "content": question}]
            )
            return UnderstoodQuery(original=question, **extract_json(text))
        except Exception as exc:  # a classifier outage must not kill the turn; the heuristic is the floor, and says so
            log.warning("anthropic understand failed, using heuristic: %s", exc)
            note(f"classifier call failed ({error_code(exc)}); used the deterministic fallback")
            return understand_heuristic(question)
