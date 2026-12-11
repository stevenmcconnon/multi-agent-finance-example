"""Who may decide a close package, and what a decision may say (close/service.py `decide`).

A refused decision never resumes the graph: the approval interrupt is not consumed, the thread still waits, nothing is
posted or rejected, and a later decision by a permitted person closes the period as before.
"""

from __future__ import annotations

import sys
from pathlib import Path
from uuid import UUID

import pytest
from finance_agents.close import service, wiring
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry, demo_source
from finance_agents.contracts import Principal, ToolCall
from finance_agents.gateway import FakeGateway
from finance_agents.harness.runner import run_tool
from langgraph.checkpoint.memory import MemorySaver

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals" / "close"))  # the scenario builders live there
import close_books  # noqa: E402

ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
BOB = Principal(user_id="bob", org_id=ORG, org_slug="acme", groups=["engineering"], roles=["viewer"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
DANA = Principal(user_id="dana", org_id=ORG, org_slug="acme", groups=["finance"], roles=["admin"])
ENTITY, PERIOD = "acme-us", "2026-11"


@pytest.fixture
def ledger():
    ledger = MemoryLedger()
    registry = close_registry(books=demo_source, ledger=ledger)
    wiring.configure(gateway=FakeGateway(), registry=registry, checkpointer=MemorySaver(), books=demo_source)
    yield ledger
    wiring.configure()


async def _start(preparer: Principal = ALICE, thread: str = "t1") -> list[str]:
    started = await service.start_close(preparer, ENTITY, PERIOD, thread)
    assert started["status"] == "awaiting_approval"
    return [e["id"] for e in started["package"]["entries"]]


async def _still_waiting(ledger: MemoryLedger, thread: str = "t1") -> None:
    assert (await service.status(CAROL, thread))["status"] == "awaiting_approval"
    assert {e.status for e in await ledger.entries(CAROL, "t", ENTITY, PERIOD)} == {"draft"}


@pytest.mark.parametrize("who", [BOB, ALICE], ids=["viewer", "analyst"])
async def test_a_viewer_or_analyst_who_rejects_everything_is_refused_and_the_controller_still_decides(ledger, who):
    ids = await _start()
    with pytest.raises(service.DecisionRefused) as refused:
        await service.decide(who, "t1", [], {i: "no" for i in ids})
    assert refused.value.code == "not_permitted_to_decide"
    await _still_waiting(ledger)
    assert (await service.decide(CAROL, "t1", ids))["status"] == "closed"


async def test_a_viewer_who_approves_is_refused_before_any_tool_runs(ledger, offline):
    ids = await _start()
    with pytest.raises(service.DecisionRefused):
        await service.decide(BOB, "t1", ids)
    assert not [e for e in offline if e[0] == "tool.call" and e[1].user_id == "bob"]
    await _still_waiting(ledger)


async def test_the_preparer_is_refused_without_consuming_the_approval_and_the_ledger_still_refuses_them(ledger):
    ids = await _start(CAROL)
    with pytest.raises(service.DecisionRefused) as refused:
        await service.decide(CAROL, "t1", ids)
    assert refused.value.code == "preparer_cannot_decide"
    await _still_waiting(ledger)
    # the second defence: a door that skipped the graph's check meets the ledger's separation of duties
    call = ToolCall(tool="post_journal_entry", arguments={"entry_id": ids[0]})
    res = await run_tool(CAROL, call, "t1", close_registry(books=demo_source, ledger=ledger), approved=True)
    assert (res.ok, res.error) == (False, "separation_of_duties")
    assert (await service.decide(DANA, "t1", ids))["status"] == "closed"


@pytest.mark.parametrize(
    "decision, why",
    [
        (lambda ids: (ids, {ids[0]: "wrong account"}), "approved and rejected"),
        (lambda ids: ([ids[0], ids[0]], {}), "more than once"),
        (lambda ids: (["je_not_in_the_package"], {}), "not in the package"),
        (lambda ids: ([], {"je_not_in_the_package": "no"}), "not in the package"),
        (lambda ids: (ids[:1], {}), "not decided"),
        (lambda ids: (ids[:1], {ids[1]: "wrong account"}), "not decided"),
        (lambda ids: ([], {}), "not decided"),
    ],
    ids=[
        "approved_and_rejected",
        "duplicate",
        "unknown_approved",
        "unknown_rejected",
        "partial_approved",
        "partial_mixed",
        "nothing_decided",
    ],
)
async def test_a_contradictory_or_unknown_decision_is_refused_without_consuming_the_approval(ledger, decision, why):
    ids = await _start()
    approved, rejected = decision(ids)
    with pytest.raises(service.DecisionRefused) as refused:
        await service.decide(CAROL, "t1", approved, rejected)
    assert refused.value.code == "invalid_decision" and why in str(refused.value)
    await _still_waiting(ledger)
    assert (await service.decide(CAROL, "t1", ids))["status"] == "closed"


def test_decision_problem_is_empty_for_a_well_formed_decision():
    assert service.decision_problem(["a", "b"], {"c": "note"}, {"a", "b", "c"}) == ""
    assert service.decision_problem([], {}) == ""
    assert service.decision_problem([], {}, set()) == ""  # an empty package is confirmed with an empty decision
    assert "not decided: b" in service.decision_problem(["a"], {}, {"a", "b"})
    assert service.decision_problem(["a"], {"a": "x"}) != ""  # without a package only the shape is checked


async def test_the_policy_names_an_explicit_decide_action_for_admins_only():
    from finance_agents.harness.runner import authorizer

    org = f"Org::{ORG}"
    allowed = {p.user_id: (await authorizer().decide(p, service.DECIDE_ACTION, org)).allow for p in (ALICE, BOB, CAROL)}
    assert allowed == {"alice": False, "bob": False, "carol": True}
    stranger = CAROL.model_copy(update={"org_id": UUID(int=2), "org_slug": "globex"})
    assert (await authorizer().decide(stranger, service.DECIDE_ACTION, org)).allow is False


async def test_an_empty_package_is_confirmed_with_an_empty_decision_and_nothing_else():
    """A clean month drafts nothing: the controller still confirms it, with approved=[] and rejected={}."""
    ledger = MemoryLedger()
    source = lambda *_: close_books.clean_month()  # noqa: E731
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=source, ledger=ledger),
        checkpointer=MemorySaver(),
        books=source,
    )
    started = await service.start_close(ALICE, ENTITY, PERIOD, "t-clean")
    assert started["status"] == "awaiting_approval" and started["package"]["entries"] == []
    with pytest.raises(service.DecisionRefused) as refused:
        await service.decide(CAROL, "t-clean", ["je_not_in_the_package"])
    assert refused.value.code == "invalid_decision"
    assert (await service.decide(CAROL, "t-clean", [], {}))["status"] == "closed"
