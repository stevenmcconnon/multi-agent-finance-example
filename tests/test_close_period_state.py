"""Where each month's close stands, for the caller's organization (close/period_state.py), offline.

The state comes from the checkpointer (the latest close of the entity and month that did not fail) and must be
confirmed by the ledger: a close whose entries the ledger no longer holds is stale and lists as not started. The
ledger swap below is what an API restart does to the in-memory ledger while Postgres keeps the checkpoints.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from close_helpers import BOB
from finance_agents.close import feedback, period_state, service, wiring
from finance_agents.close.demo_data import demo_source
from finance_agents.close.ledger import LedgerError, MemoryLedger
from finance_agents.close.tools import close_registry
from finance_agents.gateway import FakeGateway
from finance_agents.harness import runner
from langgraph.checkpoint.memory import MemorySaver
from test_close_demo_months import ALICE, CAROL, GLOBEX

NAMES = {"acme-us": "Acme US", "acme-retail": "Acme Retail", "acme-labs": "Acme Labs"}


@pytest.fixture(autouse=True)
def quiet_feedback(monkeypatch, tmp_path):
    """Rejections in these tests go to a temporary file, not data/close_feedback.jsonl."""
    monkeypatch.setattr(feedback, "FEEDBACK_FILE", tmp_path / "rejections.jsonl")


@pytest.fixture(autouse=True)
def reset_graph():
    yield
    wiring.configure()


def wire(ledger: MemoryLedger, saver: MemorySaver | None = None) -> MemorySaver:
    saver = saver or MemorySaver()
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=demo_source, ledger=ledger),
        checkpointer=saver,
        books=demo_source,
        ledger=ledger,
    )
    return saver


async def row(entity: str, period: str, who=ALICE) -> dict:
    found = await period_state.listing(who)
    (e,) = [e for e in found["entities"] if e["entity"] == entity]
    (p,) = [p for p in e["periods"] if p["period"] == period]
    return p


def state(p: dict) -> tuple:
    return p["state"], p["thread_id"], p["prepared_by"], p["decided_by"]


async def start(entity: str, period: str, thread: str, who=ALICE) -> dict:
    return await service.start_close(who, entity, period, thread)


async def approve_all(thread: str, started: dict, reject: dict | None = None) -> dict:
    reject = reject or {}
    ids = [e["id"] for e in started["package"]["entries"] if e["id"] not in reject]
    return await service.decide(CAROL, thread, ids, reject)


# ---------- the shape ----------
async def test_every_entity_has_a_name_and_every_month_starts_not_started():
    wire(MemoryLedger())
    found = await period_state.listing(ALICE)
    assert {e["entity"]: e["name"] for e in found["entities"]} == NAMES
    assert found["generate"] == {"from": "2025-01", "to": "2027-12"}
    for e in found["entities"]:
        assert e["periods"] == sorted(e["periods"], key=lambda p: p["period"])
        for p in e["periods"]:
            assert set(p) == {"period", "label", "source", "note", "state", "thread_id", "prepared_by", "decided_by"}
            assert (p["source"], state(p)) == ("demo", ("not_started", None, None, None))


# ---------- each state, from the checkpointer ----------
async def test_waiting_then_closed_names_the_thread_the_preparer_and_the_approver():
    wire(MemoryLedger())
    started = await start("acme-us", "2026-09", "t-sep")
    assert state(await row("acme-us", "2026-09")) == ("awaiting_approval", "t-sep", "alice", None)
    await approve_all("t-sep", started)
    assert state(await row("acme-us", "2026-09")) == ("closed", "t-sep", "alice", "carol")
    assert state(await row("acme-us", "2026-10")) == ("not_started", None, None, None)


async def test_a_rejected_entry_leaves_the_month_open_and_decided():
    wire(MemoryLedger())
    started = await start("acme-retail", "2026-09", "t-rej")
    dup = next(e["id"] for e in started["package"]["entries"] if e["source"] == "unposted_invoice:INV4471")
    done = await approve_all("t-rej", started, {dup: "duplicate of INV-4471"})
    assert done["status"] == "open"
    assert state(await row("acme-retail", "2026-09")) == ("open", "t-rej", "alice", "carol")


async def test_a_blocked_month_is_open_with_nobody_deciding():
    wire(MemoryLedger())
    assert (await start("acme-retail", "2026-11", "t-block"))["status"] == "blocked"
    assert state(await row("acme-retail", "2026-11")) == ("open", "t-block", "alice", None)


async def test_the_latest_close_wins_and_a_failed_one_is_ignored():
    wire(MemoryLedger())
    first = await start("acme-us", "2026-09", "t-1")
    await approve_all("t-1", first)
    await start("acme-us", "2026-09", "t-2")  # a second close of a closed month: an empty package waits
    assert state(await row("acme-us", "2026-09")) == ("awaiting_approval", "t-2", "alice", None)
    assert (await start("acme-us", "2026-09", "t-3", who=BOB))["status"] == "failed"  # bob may not read finance
    assert state(await row("acme-us", "2026-09")) == ("awaiting_approval", "t-2", "alice", None)


async def test_a_generated_month_that_was_run_joins_its_entity_list():
    wire(MemoryLedger())
    before = await period_state.listing(ALICE)
    assert "2025-01" not in [p["period"] for p in before["entities"][0]["periods"]]
    started = await start("acme-us", "2025-01", "t-gen")  # plants a bank fee, so the ledger holds its entry
    await approve_all("t-gen", started)
    p = await row("acme-us", "2025-01")
    assert (p["source"], p["label"], state(p)) == ("generated", "January 2025", ("closed", "t-gen", "alice", "carol"))
    assert p["note"].startswith("Synthetic books generated from seed ")
    periods = [p["period"] for p in (await period_state.listing(ALICE))["entities"][0]["periods"]]
    assert periods == sorted(periods) and periods[0] == "2025-01"


# ---------- tenant isolation ----------
async def test_another_organization_sees_no_entity_no_month_and_no_thread_id():
    wire(MemoryLedger())
    started = await start("acme-us", "2026-09", "t-secret")
    await approve_all("t-secret", started)
    found = await period_state.listing(GLOBEX)
    assert found == {"entities": [], "generate": None}
    assert "t-secret" not in json.dumps(found)
    assert await service.closes(GLOBEX) == []
    assert [c["thread_id"] for c in await service.closes(ALICE)] == ["t-secret"]


# ---------- the ledger has the last word ----------
async def test_a_closed_checkpoint_over_a_ledger_that_forgot_lists_as_not_started():
    """The API restarted: Postgres kept the checkpoint, the in-memory ledger came back empty. The checkpoint says
    closed, the ledger holds none of its postings: the month lists as not started and no thread id is shown."""
    saver = wire(MemoryLedger())
    started = await start("acme-us", "2026-09", "t-old")
    await approve_all("t-old", started)
    wire(MemoryLedger(), saver)
    assert state(await row("acme-us", "2026-09")) == ("not_started", None, None, None)
    runner.IDEMPOTENCY.clear()  # a real restart loses the in-memory idempotency keys too
    started = await start("acme-us", "2026-09", "t-new")  # closing again starts a fresh close, which the ledger holds
    await approve_all("t-new", started)
    assert state(await row("acme-us", "2026-09")) == ("closed", "t-new", "alice", "carol")


async def test_a_waiting_package_whose_drafts_the_ledger_forgot_lists_as_not_started():
    saver = wire(MemoryLedger())
    await start("acme-us", "2026-10", "t-wait")
    wire(MemoryLedger(), saver)
    assert state(await row("acme-us", "2026-10")) == ("not_started", None, None, None)


async def test_a_clean_month_is_closed_only_when_an_earlier_close_shows_the_ledger_did_not_restart():
    """A clean month posts nothing, so the ledger has no row to show for it. It counts as closed when a close of the
    same organization that finished no later has its entries in the ledger: the ledger forgets everything at once."""
    saver = wire(MemoryLedger())
    started = await start("acme-us", "2026-08", "t-aug-alone")
    await approve_all("t-aug-alone", started)
    assert state(await row("acme-us", "2026-08"))[0] == "not_started"  # nothing yet vouches for the ledger
    sep = await start("acme-us", "2026-09", "t-sep")
    await approve_all("t-sep", sep)
    aug = await start("acme-us", "2026-08", "t-aug")
    await approve_all("t-aug", aug)
    assert state(await row("acme-us", "2026-08")) == ("closed", "t-aug", "alice", "carol")
    wire(MemoryLedger(), saver)  # the ledger restarts: September's postings are gone, so August is unproven too
    assert state(await row("acme-us", "2026-08"))[0] == "not_started"
    runner.IDEMPOTENCY.clear()
    again = await start("acme-us", "2026-09", "t-sep-again")
    await approve_all("t-sep-again", again)  # finished AFTER August's close, so it cannot vouch for it
    assert state(await row("acme-us", "2026-08"))[0] == "not_started"


async def test_a_ledger_that_cannot_be_read_confirms_nothing():
    class Down(MemoryLedger):
        async def entries(self, principal, actor, entity, period):
            raise LedgerError("unavailable")

    ledger = MemoryLedger()
    saver = wire(ledger)
    started = await start("acme-us", "2026-09", "t-sep")
    await approve_all("t-sep", started)
    wire(Down(), saver)
    assert state(await row("acme-us", "2026-09"))[0] == "not_started"


async def test_the_scan_never_reads_a_thread_while_the_saver_is_listing():
    """AsyncPostgresSaver holds one connection lock while `alist` iterates and takes it again in `aget_tuple`; a read
    inside the scan would wait forever (found against the live Postgres). This saver locks the same way."""

    class LockingSaver(MemorySaver):
        def __init__(self) -> None:
            super().__init__()
            self.lock = asyncio.Lock()

        async def alist(self, *args, **kwargs):
            async with self.lock:
                async for t in super().alist(*args, **kwargs):
                    yield t

        async def aget_tuple(self, config):
            async with self.lock:
                return await super().aget_tuple(config)

    ledger = MemoryLedger()
    wire(ledger, LockingSaver())
    await start("acme-us", "2026-09", "t-lock")
    found = await asyncio.wait_for(service.closes(ALICE), timeout=5)
    assert [c["thread_id"] for c in found] == ["t-lock"]
