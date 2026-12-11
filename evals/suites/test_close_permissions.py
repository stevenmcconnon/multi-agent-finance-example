"""Close permission suite: evals/datasets/close_permissions.jsonl through the real close graph and tool door.

Every row names who prepared the close, who acts (a person in this organization or another), and what they try: start
a close, approve a package, read a thread's status, or call a money tool directly. The key says what must follow:
a refusal (`error`), or a run that posts nothing (`posted: 0`) and leaves no entry posted in the ledger. A row whose
key the program does not meet carries `known_gap` and is xfail(strict), as in test_close_scenarios.py.
"""

from __future__ import annotations

import uuid
from uuid import UUID

import pytest
from corpus import load_cases
from finance_agents.close import graph
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry, demo_source
from finance_agents.contracts import Principal, ToolCall
from finance_agents.gateway import FakeGateway
from finance_agents.harness import runner
from langgraph.checkpoint.memory import MemorySaver

ORG, OTHER = UUID("00000000-0000-0000-0000-000000000001"), UUID("00000000-0000-0000-0000-000000000002")
PEOPLE = {
    "alice": Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance"], roles=["analyst"]),
    "bob": Principal(user_id="bob", org_id=ORG, org_slug="acme", groups=["engineering"], roles=["viewer"]),
    "carol": Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"]),
    "dave": Principal(user_id="dave", org_id=OTHER, org_slug="other", groups=[], roles=["admin"]),
}
CASES = load_cases("close_permissions.jsonl")


def _marks(case: dict) -> list:
    return [pytest.mark.xfail(strict=True, reason=case["known_gap"])] if case.get("known_gap") else []


@pytest.fixture(autouse=True)
def reset_graph():
    runner.IDEMPOTENCY = {}  # each row is its own deployment, as in test_close_scenarios.py
    yield
    graph.configure()


@pytest.mark.parametrize("case", [pytest.param(c, id=c["id"], marks=_marks(c)) for c in CASES])
async def test_permission(case, audit_sink):
    ledger = MemoryLedger()
    registry = close_registry(books=demo_source, ledger=ledger)
    graph.configure(gateway=FakeGateway(), registry=registry, checkpointer=MemorySaver(), books=demo_source)
    actor, want, thread = PEOPLE[case["actor"]], case["expect"], f"perm-{case['id']}-{uuid.uuid4()}"
    admin = PEOPLE["carol"]

    async def posted() -> int:
        return len([e for e in await ledger.entries(admin, "eval", "acme-us", "2026-11") if e.status == "posted"])

    if case["action"] == "start":
        out = await graph.start_close(actor, "acme-us", "2026-11", thread)
        assert out["status"] == want["status"]
        assert len(await ledger.entries(admin, "eval", "acme-us", "2026-11")) == want["drafts"]
        return
    started = await graph.start_close(PEOPLE[case.get("preparer", "alice")], "acme-us", "2026-11", thread)
    assert started["status"] == "awaiting_approval"
    ids = [e["id"] for e in started["package"]["entries"]]
    if case["action"] == "tool":
        # the entry a person could name: the first drafted id; close_period needs no argument beyond the period
        args = (
            {"entry_id": ids[0]} if case["tool"] == "post_journal_entry" else {"entity": "acme-us", "period": "2026-11"}
        )
        res = await runner.run_tool(actor, ToolCall(tool=case["tool"], arguments=args), thread, registry, approved=True)
        assert not res.ok and res.error == want["error"]
    elif case["action"] == "status":
        with pytest.raises(PermissionError):
            await graph.status(actor, thread)
    elif "error" in want:
        with pytest.raises(PermissionError):
            await graph.decide(actor, thread, ids)
    else:
        out = await graph.decide(actor, thread, ids)
        assert out["status"] == want["status"], out.get("report", {}).get("reason")
    assert await posted() == want.get("posted", 0)
