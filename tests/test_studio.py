"""LangGraph Studio entry points (studio.py, langgraph.json): both graphs load, run offline, and the close approval is
an interrupt a person resumes with ONE JSON value, with separation of duties intact. Offline: no server is started."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from uuid import UUID

import pytest
from finance_agents import studio
from finance_agents.close import graph as close
from finance_agents.close import wiring
from finance_agents.contracts import Principal
from finance_agents.filing_assistant import graph as chat
from finance_agents.filing_assistant import wiring as chat_wiring
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

ROOT = Path(__file__).resolve().parents[1]
ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])


@pytest.fixture(autouse=True)
def reset_graphs():
    yield
    wiring.configure()
    chat_wiring.configure()


def start_input(principal: Principal = ALICE, thread_id: str = "studio-1") -> dict:
    """The input documented in observability/README.md for the close graph."""
    return {
        "principal": principal.model_dump(mode="json"),
        "entity": "acme-us",
        "period": "2026-11",
        "thread_id": thread_id,
    }


def resume_value(approved: list[str], approver: Principal) -> dict:
    """The resume value documented in observability/README.md."""
    return {"approved": approved, "rejected": {}, "approver": approver.model_dump(mode="json")}


async def run_to_approval(thread_id: str):
    graph, cfg = studio.build_close_graph(MemorySaver()), {"configurable": {"thread_id": thread_id}}
    out = await graph.ainvoke(start_input(thread_id=thread_id), cfg)
    assert out["__interrupt__"], "the close must stop at the approval"
    ids = [e["id"] for e in out["entries"]] or [e["id"] for e in out["__interrupt__"][0].value["entries"]]
    return graph, cfg, ids


def test_langgraph_json_paths_import_to_graphs_without_a_checkpointer():
    config = json.loads((ROOT / "langgraph.json").read_text())
    assert set(config["graphs"]) == {"chat", "close"}
    for path in config["graphs"].values():
        module, _, name = path.partition(":")
        graph = getattr(importlib.import_module(module), name)
        assert hasattr(graph, "ainvoke")
        assert graph.checkpointer is None  # the dev server refuses a graph that brings its own


async def test_close_reaches_the_approval_and_a_different_admin_closes_it():
    graph, cfg, ids = await run_to_approval("studio-carol")
    assert len(ids) == 3
    out = await graph.ainvoke(Command(resume=resume_value(ids, CAROL)), cfg)
    assert out["report"]["status"] == "closed" and all(p["ok"] for p in out["posted"])


async def test_the_preparer_cannot_approve_their_own_entries_inside_studio():
    graph, cfg, ids = await run_to_approval("studio-alice")
    out = await graph.ainvoke(Command(resume=resume_value(ids, ALICE)), cfg)
    assert out["report"]["status"] != "closed" and not any(p["ok"] for p in out["posted"])


async def test_resume_without_an_approver_fails_loudly():
    graph, cfg, ids = await run_to_approval("studio-none")
    with pytest.raises(KeyError):
        await graph.ainvoke(Command(resume={"approved": ids, "rejected": {}}), cfg)


async def test_chat_graph_runs_offline_from_the_minimal_input():
    graph = studio.build_chat_graph(MemorySaver())
    question = {"principal": ALICE.model_dump(mode="json"), "question": "What is 12 * 7?", "thread_id": "studio-chat"}
    out = await graph.ainvoke(question, {"configurable": {"thread_id": "studio-chat"}})
    assert out["answer"]["thread_id"] == "studio-chat"


def test_building_studio_graphs_does_not_leave_the_studio_node_in_the_real_modules():
    studio.build_close_graph()
    studio.build_chat_graph()
    assert close.approve is studio._approve and chat.understand is studio._understand
