"""FakeGateway: deterministic, offline. Answers are built ONLY from the evidence in the prompt.

Owns the `FakeGateway` adapter (the `ModelGateway` methods, one usage record per call) and the token estimate. The
heuristics it calls live in gateway/offline_understanding.py and gateway/offline_writer.py, and the prompt protocol
in gateway/protocol.py. It reports itself as "offline-stub" everywhere (GET /config, audit rows, the verifier name)
so nobody takes it for a model.

In production: Bedrock (gateway/bedrock.py) understands, plans, writes and verifies.
In this demo: this stub does all four with rules, because the local stack runs without cloud spend.

  role        receives                       stand-in returns                      real model (production)
  understand  the question text              intent, entities, concepts, years     Claude Haiku 5.5, small tier
              (understand_heuristic)
  plan        the question, its              the ToolCalls a model would propose,  Claude Sonnet 5.5, large tier,
              UnderstoodQuery, the ToolSpec  never outside the menu                native tool use
              menu (plan_heuristic)
  generate    "QUESTION: ..." then           fact lines plus the best verbatim     Claude Sonnet 5.5, large tier
              "EVIDENCE:" and numbered       sentence per item, cited [n], or
              "[n] text" lines               ABSTAIN_TEXT (write_extractive)
  verify      "ANSWER: ..." then             JSON grounded, confidence,            Claude Haiku 5.5, small tier
              "EVIDENCE:" and "[n] ..."      unsupported_claims (verify_extractive)

The tier of each real model is gateway/routes.py `ROUTES`; the Bedrock calls are in gateway/bedrock.py.
"""

from __future__ import annotations

import json

from ..contracts import ModelRole, ModelUsage, ToolCall, ToolSpec, UnderstoodQuery
from ..observability import usage
from .offline_understanding import plan_heuristic, understand_heuristic
from .offline_writer import verify_extractive, write_extractive


def estimate_tokens(text: str) -> int:
    """Four characters a token: the estimate every offline count here uses, and the turn budget is charged with."""
    return len(text) // 4


class FakeGateway:
    model_name = "offline-stub"  # HR_MODEL_BACKEND=fake selects it; the name says what it is

    async def _record(self, task: str, prompt: str, out: str) -> None:
        # latency 0: the stub computes nothing worth timing. Counts are estimates, and say so.
        await usage.record_call(task, self.model_name, estimate_tokens(prompt), estimate_tokens(out), estimated=True)

    async def understand(self, question: str) -> UnderstoodQuery:
        understood = understand_heuristic(question)
        await self._record("understand", question, understood.model_dump_json())
        return understood

    async def plan(self, question: str, understood: UnderstoodQuery, tools: list[ToolSpec]) -> list[ToolCall]:
        calls = plan_heuristic(question, understood, tools)
        await self._record("plan", question + understood.model_dump_json(), json.dumps([c.model_dump() for c in calls]))
        return calls

    async def complete(
        self,
        role: ModelRole,
        system: str,
        messages: list[dict],
        *,
        max_tokens: int = 1024,
        json_schema: dict | None = None,
    ) -> tuple[str, ModelUsage]:
        prompt = "\n".join(str(m.get("content", "")) for m in messages)
        used = ModelUsage(input_tokens=estimate_tokens(prompt), model=self.model_name)
        out = verify_extractive(prompt) if role == ModelRole.verify else write_extractive(prompt)
        used.output_tokens = estimate_tokens(out)
        await self._record(role.value, prompt, out)
        return out, used
