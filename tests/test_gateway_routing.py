"""Model routing: one table (gateway/routes.py), every gateway method resolves through it, and an unrouted task
fails closed. The expected ids below are what the adapter used before the table existed (generate and plan on the
generation model; verify and understand on the verifier model), so this file also proves the refactor changed none."""

from __future__ import annotations

import pytest
from finance_agents.config import settings
from finance_agents.contracts import ModelRole
from finance_agents.gateway.bedrock import BedrockGateway
from finance_agents.gateway.offline_understanding import understand_heuristic
from finance_agents.gateway.routes import ROUTES, UnroutedTask, model_for
from finance_agents.interfaces import ModelGateway


class _Client:
    def __init__(self):
        self.model_ids: list[str] = []

    def converse(self, **kwargs):
        self.model_ids.append(kwargs["modelId"])
        return {"stopReason": "end_turn", "output": {"message": {"content": [{"text": "{}"}]}}}


@pytest.fixture(autouse=True)
def two_models(monkeypatch):
    monkeypatch.setattr(settings, "bedrock_generation_model", "large-model")
    monkeypatch.setattr(settings, "bedrock_verifier_model", "small-model")


async def _call(gw: BedrockGateway, method: str, task: str) -> None:
    if method == "understand":
        await gw.understand("hello")
    elif method == "plan":
        from finance_agents.contracts import ToolSpec

        tool = ToolSpec(name="facts_sql", description="d", input_schema={"type": "object"})
        await gw.plan("q", understand_heuristic("q"), [tool])
    else:
        await gw.complete(ModelRole(task), "system", [{"role": "user", "content": "x"}])


# gateway method (and role for `complete`) -> task kind. A method added to the protocol fails the test below.
CALLS = [("understand", "understand"), ("plan", "plan"), ("complete", "generate"), ("complete", "verify")]


def test_every_gateway_method_has_a_route():
    methods = {n for n, v in vars(ModelGateway).items() if callable(v) and not n.startswith("_")}
    assert methods == {m for m, _ in CALLS}
    assert {r.value for r in ModelRole} | {"plan"} <= ROUTES.keys()
    assert all(r.reason for r in ROUTES.values())


@pytest.mark.parametrize(("method", "task"), CALLS)
async def test_each_method_is_sent_the_model_its_route_names(method, task):
    client = _Client()
    await _call(BedrockGateway(client=client), method, task)
    assert client.model_ids[-1] == model_for(task)
    assert client.model_ids == [{"understand": "small-model", "verify": "small-model"}.get(task, "large-model")]


def test_the_understand_role_is_a_route_too():
    assert BedrockGateway().models == {
        ModelRole.generate: "large-model",
        ModelRole.verify: "small-model",
        ModelRole.understand: "small-model",
    }


def test_defaults_are_the_ids_used_before_the_table(monkeypatch):
    monkeypatch.undo()  # the real settings
    assert model_for("generate") == model_for("plan") == settings.bedrock_generation_model
    assert model_for("verify") == model_for("understand") == settings.bedrock_verifier_model


async def test_overriding_a_setting_changes_the_resolved_model(monkeypatch):
    monkeypatch.setattr(settings, "bedrock_verifier_model", "other-small")
    client = _Client()
    await BedrockGateway(client=client).understand("hello")
    assert client.model_ids == ["other-small"]
    assert model_for("generate") == "large-model"


@pytest.mark.parametrize("task", ["summarise", "", "decide_money"])
def test_an_unrouted_task_fails_closed(task):
    with pytest.raises(UnroutedTask):
        model_for(task)
