"""Model usage and cost: every model call leaves a Prometheus count, an LLM span and one audit row.

The run context (use case, who, thread) is set once per run by the graph entry points; the gateways call
`record_call` and know nothing of either. A call made outside any run is recorded as use case "unknown", never
dropped. Nothing here takes prompt or reply text, so none can reach a label, a span or a row.

In production: prices from the provider's current price sheet, and a per-organization budget alarm on the sum of
the audit rows.
In this demo: token counts are estimates offline and prices are unset, because no paid model is called.
"""

from __future__ import annotations

import time
from contextvars import ContextVar

from ..authz import audit
from ..config import settings
from ..contracts import Principal
from . import metrics
from .otel import get_tracer

# (use case, principal, thread id, release). shortcut: set without a reset token, because the chat entry points are
# async generators and a reset from another context raises; each request runs in its own task context, so a value does
# not leak between requests. Upgrade when a worker reuses one task for runs of different organizations.
_run: ContextVar[tuple[str, Principal | None, str | None, dict[str, str] | None]] = ContextVar(
    "model_usage_run", default=("unknown", None, None, None)
)


def begin(
    use_case: str, principal: Principal, thread_id: str | None = None, release: dict[str, str] | None = None
) -> None:
    """`release`: the agent version and cohort the run was assigned (close/versions.py), so cost and latency can be
    compared by cohort."""
    _run.set((use_case, principal, thread_id, release))


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """None when the operator has not filled in this model's prices: an unset price is not a zero cost."""
    price = settings.model_price_usd_per_million_tokens.get(model) or {}
    if not (price.get("input") or price.get("output")):
        return None
    return (input_tokens * price.get("input", 0.0) + output_tokens * price.get("output", 0.0)) / 1_000_000


async def record_call(
    task: str,
    model: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    latency_ms: int = 0,
    outcome: str = "ok",
    *,
    estimated: bool = False,
) -> None:
    use_case, principal, thread_id, release = _run.get()
    metrics.MODEL_CALLS.labels(use_case, task, model, outcome).inc()
    metrics.MODEL_TOKENS.labels(use_case, task, model, "input").inc(input_tokens)
    metrics.MODEL_TOKENS.labels(use_case, task, model, "output").inc(output_tokens)
    cost = cost_usd(model, input_tokens, output_tokens)
    row = {
        "use_case": use_case,
        "task": task,
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "latency_ms": latency_ms,
        "outcome": outcome,
        "estimated": estimated,
        **({"cost_usd": cost} if cost is not None else {}),
        **({"release_version": release["version"], "release_cohort": release["cohort"]} if release else {}),
    }
    _span(row)
    await audit.record("model.call", principal, row, thread_id)


def _span(row: dict) -> None:
    """One LLM span under the current span, with its real start time (the pattern of `record_tool_span`)."""
    try:
        end = time.time_ns()
        span = get_tracer("finance_agents.gateway").start_span(
            f"model {row['task']}",
            start_time=end - row["latency_ms"] * 1_000_000,
            attributes={
                "openinference.span.kind": "LLM",
                "llm.model_name": row["model"],
                "llm.token_count.prompt": row["input_tokens"],
                "llm.token_count.completion": row["output_tokens"],
                "llm.token_count.total": row["input_tokens"] + row["output_tokens"],
                "usage.use_case": row["use_case"],
                "usage.task": row["task"],
                "usage.estimated": row["estimated"],
                **({"usage.cost_usd": row["cost_usd"]} if "cost_usd" in row else {}),
            },
        )
        span.end(end_time=end)
    except Exception:  # tracing must never break a model call
        pass
