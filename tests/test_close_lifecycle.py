"""Close graph lifecycle: a full run, rejection, retry of a started thread, crash resume, failed runs, org isolation."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

import pytest
from close_helpers import (
    ALICE,
    BOB,
    CAROL,
    ENTITY,
    FEE,
    INVOICE,
    OTHER_ORG,
    PERIOD,
    PREPAID,
    amounts,
    reset_graph,
    setup,
    sink,
)
from finance_agents.close import graph, service
from finance_agents.contracts import ModelRole, ModelUsage
from finance_agents.gateway import FakeGateway


async def test_full_run_closes_the_period():
    ledger = setup()
    started = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    assert started["status"] == "awaiting_approval"
    package = started["package"]
    assert amounts(package["entries"]) == sorted([FEE, INVOICE, PREPAID])
    assert [f["kind"] for f in package["needs_a_person"]] == ["amount_mismatch"]
    [commentary] = package["commentary"]
    assert commentary["grounded"] and any("FIN-POL-004" in c["title"] for c in commentary["citations"])
    assert any("Ledger detail" in c["title"] for c in commentary["citations"])

    done = await service.decide(CAROL, "t1", [e["id"] for e in package["entries"]])
    report = done["report"]
    assert done["status"] == "closed" and report["trial_balance_sums_to_zero"]
    assert report["adjusted_trial_balance"]["6100"] == 480_000
    assert report["adjusted_trial_balance"]["1000"] == 6_413_500
    assert {e.status for e in await ledger.entries(CAROL, "t", ENTITY, PERIOD)} == {"posted"}
    assert (await service.status(CAROL, "t1"))["status"] == "closed"


async def test_separation_of_duties_refuses_the_preparer_and_the_package_still_waits():
    ledger = setup()
    started = await service.start_close(CAROL, ENTITY, PERIOD, "t1")
    with pytest.raises(service.DecisionRefused) as refused:
        await service.decide(CAROL, "t1", [e["id"] for e in started["package"]["entries"]])
    assert refused.value.code == "preparer_cannot_decide"
    assert (await service.status(CAROL, "t1"))["status"] == "awaiting_approval"
    assert {e.status for e in await ledger.entries(CAROL, "t", ENTITY, PERIOD)} == {"draft"}


async def test_rejection_is_recorded_and_the_rest_post(sink):
    ledger = setup()
    started = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    first, *rest = started["package"]["entries"]
    done = await service.decide(CAROL, "t1", [e["id"] for e in rest], {first["id"]: "wrong account"})
    assert done["status"] == "open"
    assert [(r["entry_id"], r["note"], r["rejected_by"]) for r in sink()] == [(first["id"], "wrong account", "carol")]
    assert sorted(e.status for e in await ledger.entries(CAROL, "t", ENTITY, PERIOD)) == ["draft", "posted", "posted"]


async def test_viewer_fails_and_drafts_nothing():
    ledger = setup()
    out = await service.start_close(BOB, ENTITY, PERIOD, "t1")
    assert out["status"] == "failed" and any("forbidden" in e for e in out["report"]["errors"])
    assert await ledger.entries(CAROL, "t", ENTITY, PERIOD) == []


async def test_the_same_close_twice_drafts_the_same_entries_and_posts_once():
    ledger = setup()
    one = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    two = await service.start_close(ALICE, ENTITY, PERIOD, "t2")
    ids = [e["id"] for e in one["package"]["entries"]]
    assert ids == [e["id"] for e in two["package"]["entries"]] and len(ledger._entries) == 3
    assert (await service.decide(CAROL, "t1", ids))["status"] == "closed"
    again = await service.decide(CAROL, "t2", ids)
    assert again["status"] == "closed" and all(p["ok"] for p in again["report"]["posted"])
    assert {e.approved_by for e in await ledger.entries(CAROL, "t", ENTITY, PERIOD)} == {"carol"}


async def test_an_id_outside_the_package_is_refused_without_calling_the_tool(offline):
    setup()
    await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    with pytest.raises(service.DecisionRefused) as refused:
        await service.decide(CAROL, "t1", ["je_not_in_the_package"])
    assert refused.value.code == "invalid_decision"
    assert not [e for e in offline if e[0] == "tool.call" and e[2].get("tool") == "post_journal_entry"]
    assert (await service.status(CAROL, "t1"))["status"] == "awaiting_approval"


class _MadeUpNumbers(FakeGateway):
    async def complete(self, role, system, messages, **kwargs):
        if role == ModelRole.generate:
            return "Software expense rose $9,999.00.", ModelUsage(model="made-up")
        return await super().complete(role, system, messages, **kwargs)


async def test_the_model_never_originates_a_number():
    setup(gateway=_MadeUpNumbers())
    out = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    [commentary] = out["package"]["commentary"]
    assert commentary["grounded"] is False and commentary["text"] == ""
    snap = await graph._graph().aget_state(service._config("t1"))
    [variance] = [f for f in snap.values["findings"] if f["kind"] == "variance"]
    assert "explanation needed from a person" in variance["summary"] and variance["level"] == "confirm"
    assert amounts(out["package"]["entries"]) == sorted([FEE, INVOICE, PREPAID])


async def test_specialists_run_in_one_superstep():
    setup()
    seen: list[str] = []
    state = {"principal": ALICE.model_dump(mode="json"), "entity": ENTITY, "period": PERIOD, "thread_id": "t1"}
    config = {"configurable": {"thread_id": "t1"}}
    async for update in graph._graph().astream(state, config, stream_mode="updates"):
        seen += [n for n in update if not n.startswith("__")]
    assert set(seen[:3]) == {"bank", "subledger", "flux"} and seen[3] == "prepare"


async def test_another_orgs_approver_is_refused():
    setup()
    await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    stranger = CAROL.model_copy(update={"org_id": OTHER_ORG, "org_slug": "globex"})
    with pytest.raises(PermissionError):
        await service.decide(stranger, "t1", [])


async def test_starting_a_thread_twice_returns_the_same_run():
    ledger = setup()
    one = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    two = await service.start_close(ALICE, ENTITY, PERIOD, "t1")  # a retried Temporal activity does exactly this
    assert two == one
    snap = await graph._graph().aget_state(service._config("t1"))
    assert len(snap.values["entries"]) == 3 and len(snap.values["findings"]) == 7
    ids = [e["id"] for e in one["package"]["entries"]]
    done = await service.decide(CAROL, "t1", ids)
    again = await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    assert done["status"] == again["status"] == "closed" and again["report"] == done["report"]
    assert {e.status for e in await ledger.entries(CAROL, "t", ENTITY, PERIOD)} == {"posted"}


async def test_a_refused_start_does_not_hold_the_period_for_the_next_caller():
    ledger = setup()
    assert (await service.start_close(BOB, ENTITY, PERIOD, "t1"))["status"] == "failed"  # bob may not read finance
    out = await service.start_close(ALICE, ENTITY, PERIOD, "t1")  # the same thread id: one close per org+entity+period
    assert out["status"] == "awaiting_approval" and len(out["package"]["entries"]) == 3
    snap = await graph._graph().aget_state(service._config("t1"))
    assert len(snap.values["findings"]) == 7 and not snap.values["errors"]  # reducers did not carry bob's run over
    assert snap.values["principal"]["user_id"] == "alice"
    done = await service.decide(CAROL, "t1", [e["id"] for e in out["package"]["entries"]])
    assert done["status"] == "closed"
    assert {e.status for e in await ledger.entries(CAROL, "t", ENTITY, PERIOD)} == {"posted"}
    assert (await service.start_close(BOB, ENTITY, PERIOD, "t1"))[
        "status"
    ] == "closed"  # a closed run is never replaced


async def test_another_org_can_neither_read_nor_restart_a_thread():
    setup()
    await service.start_close(ALICE, ENTITY, PERIOD, "t1")
    stranger = CAROL.model_copy(update={"org_id": OTHER_ORG, "org_slug": "globex"})
    with pytest.raises(PermissionError):
        await service.status(stranger, "t1")
    with pytest.raises(PermissionError):
        await service.start_close(stranger, ENTITY, PERIOD, "t1")


async def test_start_close_after_a_crash_resumes_to_the_same_package(monkeypatch):
    setup()
    clean = (await service.start_close(ALICE, ENTITY, PERIOD, "ok"))["package"]

    setup()
    real, calls = graph.Analyst.review, {"n": 0}

    async def once_broken(self, state):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("worker died")
        return await real(self, state)

    monkeypatch.setattr(graph.Analyst, "review", once_broken)
    with pytest.raises(RuntimeError):
        await service.start_close(ALICE, ENTITY, PERIOD, "retry")
    out = await service.start_close(ALICE, ENTITY, PERIOD, "retry")
    assert out["status"] == "awaiting_approval" and out["package"] == clean
