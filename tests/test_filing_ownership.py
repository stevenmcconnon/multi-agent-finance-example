"""Filing assistant thread ownership, replay and checkpoint storage."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

import pytest
from filing_helpers import ALICE, BOB, wired
from finance_agents.filing_assistant import wiring
from finance_agents.filing_assistant.service import replay, run_turn
from langgraph.checkpoint.memory import MemorySaver


async def test_replay_returns_ordered_checkpoints(wired):
    await run_turn(ALICE, "What did AAPL say about net sales?", "t-replay")
    cps = await replay(ALICE, "t-replay")
    assert len(cps) >= 3
    assert [c["step"] for c in cps] == sorted(c["step"] for c in cps)
    assert cps[0]["node"] == "__start__" and cps[-1]["node"] == "answer" and cps[-1]["state_summary"]["answered"]
    nodes = [c["node"] for c in cps]
    assert nodes.index("plan") < nodes.index("act") < nodes.index("generate")
    assert cps[nodes.index("plan")]["state_summary"]["planned_tools"] == ["search_documents"]
    assert all({"checkpoint_id", "step", "node", "state_summary", "at"} <= set(c) for c in cps)


async def test_thread_belongs_to_its_owner(wired):
    await run_turn(ALICE, "What did AAPL say about net sales?", "t-owned")
    with pytest.raises(PermissionError):
        await replay(BOB, "t-owned")
    with pytest.raises(PermissionError):
        await run_turn(BOB, "anything?", "t-owned")


async def test_startup_without_postgres_falls_back_only_in_local_mode(monkeypatch):
    monkeypatch.setattr(wiring.settings, "database_url", "postgresql://x:x@127.0.0.1:1/x")
    wiring.configure()
    monkeypatch.setattr(wiring.settings, "hr_mode", "aws")
    with pytest.raises(RuntimeError):
        await wiring.startup()
    monkeypatch.setattr(wiring.settings, "hr_mode", "local")
    await wiring.startup()
    assert isinstance(wiring._checkpointer, MemorySaver)
    await wiring.shutdown()


async def test_checkpoints_are_stored_under_the_filing_prefix(wired):
    """The close graph shares the Postgres saver, so the filing chat's thread X is checkpointed as `filing:X` while
    the API, the ownership check and the replay keep the caller's plain id."""
    saver = MemorySaver()
    wiring.configure(gateway=wired["gateway"], registry=wiring._reg(), checkpointer=saver)
    ans = await run_turn(ALICE, "What did AAPL say about net sales in 2023?", "t-prefix")
    assert ans.thread_id == "t-prefix"
    assert await saver.aget_tuple({"configurable": {"thread_id": "filing:t-prefix"}}) is not None
    assert await saver.aget_tuple({"configurable": {"thread_id": "t-prefix"}}) is None
    assert [s["node"] for s in await replay(ALICE, "t-prefix")][-1] == "answer"
