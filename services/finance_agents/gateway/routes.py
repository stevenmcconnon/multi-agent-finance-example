"""Model routing: one table from a task kind to a model tier, with the reason on each row.

A gateway method names its task kind and asks `model_for`; nothing else in the repo picks a model id. The tier ->
setting map is read at call time, so an environment override (BEDROCK_GENERATION_MODEL, BEDROCK_VERIFIER_MODEL)
moves every task on that tier. `vendor` picks which pair of settings names the tiers (Bedrock, or the Anthropic API
directly); the routes themselves are shared.

In production: a mid tier (planning on a cheaper model than the writer) and a per-task evaluation of each row's
quality against its cost.
In this demo: two tiers, because config.py holds two model ids and `plan` has always run on the generation model;
the refactor into this table changed no resolved id (tests/test_gateway_routing.py pins each one).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..config import settings


class UnroutedTask(ValueError):
    """The task kind has no model: it is unknown, or it is one code decides. Never answered with a default model."""


@dataclass(frozen=True)
class Route:
    tier: str | None  # a key of TIER_SETTING; None = no model may answer this task
    reason: str


# The setting that names each tier's model id, per model vendor. The same two tiers on both: one route table.
TIER_SETTING = {
    "bedrock": {"small": "bedrock_verifier_model", "large": "bedrock_generation_model"},
    "anthropic": {"small": "anthropic_verifier_model", "large": "anthropic_generation_model"},
}

ROUTES: dict[str, Route] = {
    "understand": Route("small", "classifying a question into intent, entities and concepts is short and structured"),
    "verify": Route("small", "checking a draft against its evidence is a narrow yes/no with a short JSON reply"),
    "plan": Route("large", "choosing tools needs the writer's tool-use quality (no mid-size model id is configured)"),
    "generate": Route("large", "the text a controller or analyst reads and cites is the one place quality is bought"),
    "decide_money": Route(None, "an amount, a rate or an approval is computed by code and checked by a person"),
}


def model_for(task: str, vendor: str = "bedrock") -> str:
    route = ROUTES.get(task)
    if route is None:
        raise UnroutedTask(f"unknown model task {task!r}; add a row to gateway/routes.py ROUTES")
    if route.tier is None:
        raise UnroutedTask(f"task {task!r} has no model: {route.reason}")
    return str(getattr(settings, TIER_SETTING[vendor][route.tier]))
