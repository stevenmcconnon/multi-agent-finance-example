"""The demo's lived-in state (close/seed.py): closes made through the production path, idempotent, honest after the
ledger forgets, and run at API start-up only in local mode with the offline stand-in model."""

from __future__ import annotations

import asyncio
import logging
import time

import pytest
from finance_agents.close import feedback, ledger, period_state, seed, service, wiring
from finance_agents.close.ledger import MemoryLedger
from finance_agents.config import settings
from finance_agents.harness import runner
from test_close_period_state import wire

REAL_AT_STARTUP = seed.at_startup  # tests/conftest.py replaces it for every other test

# (entity, period) -> (state, prepared_by, decided_by) after the seed; every other listed month is not started
TARGET = {
    ("acme-us", "2026-05"): ("closed", "alice", "carol"),
    ("acme-us", "2026-06"): ("closed", "alice", "carol"),
    ("acme-us", "2026-07"): ("closed", "alice", "carol"),
    ("acme-retail", "2026-07"): ("closed", "alice", "carol"),
    ("acme-retail", "2026-08"): ("closed", "alice", "carol"),
    ("acme-retail", "2026-09"): ("open", "alice", "carol"),
    ("acme-retail", "2026-10"): ("awaiting_approval", "alice", None),
    ("acme-labs", "2026-09"): ("closed", "alice", "carol"),
    ("acme-labs", "2026-10"): ("open", "alice", "carol"),
    ("acme-labs", "2026-11"): ("awaiting_approval", "alice", None),
}


@pytest.fixture(autouse=True)
def quiet_feedback(monkeypatch, tmp_path):
    monkeypatch.setattr(feedback, "FEEDBACK_FILE", tmp_path / "rejections.jsonl")
    yield
    wiring.configure()


async def states() -> dict[tuple[str, str], tuple]:
    found = await period_state.listing(seed.PEOPLE["alice"])
    return {
        (e["entity"], p["period"]): (p["state"], p["thread_id"], p["prepared_by"], p["decided_by"])
        for e in found["entities"]
        for p in e["periods"]
    }


def without_threads(found: dict) -> dict:
    return {k: (v[0], v[2], v[3]) for k, v in found.items()}


async def test_the_seed_puts_each_entity_in_its_planned_state():
    wire(MemoryLedger())
    await seed.seed()
    found = await states()
    assert {k: (v[0], v[2], v[3]) for k, v in found.items() if v[0] != "not_started"} == TARGET
    assert all(found[k][1] for k in TARGET)  # each has a thread a person can open
    for month in (("acme-us", "2026-08"), ("acme-us", "2026-11"), ("acme-us", "2026-12")):
        assert found[month] == ("not_started", None, None, None)  # the owner demos these live
    assert found[("acme-retail", "2026-11")][0] == found[("acme-labs", "2026-12")][0] == "not_started"


async def test_the_rejections_carry_their_notes_in_the_report():
    wire(MemoryLedger())
    await seed.seed()
    found = await states()
    for month, source in ((("acme-retail", "2026-09"), "INV4471"), (("acme-labs", "2026-10"), "QH-2290")):
        report = (await service.status(seed.PEOPLE["carol"], found[month][1]))["report"]
        (rejected,) = [e for e in report["entries"] if "rejection_note" in e]
        assert rejected["source"].endswith(source) and report["decided_by"] == "carol"
        assert rejected["rejection_note"] == seed.REJECTIONS[month][1]


async def test_running_the_seed_twice_changes_nothing():
    wire(MemoryLedger())
    await seed.seed()
    before, closes = await states(), len(await service.closes(seed.PEOPLE["alice"]))
    done = await seed.seed()
    assert await states() == before and len(await service.closes(seed.PEOPLE["alice"])) == closes
    assert {what for _, _, what in done} == {"kept"}


async def test_after_the_ledger_forgets_the_listing_does_not_lie_and_the_seed_restores_it():
    saver = wire(MemoryLedger())
    await seed.seed()
    first = await states()
    wire(MemoryLedger(), saver)  # an API restart: Postgres kept the checkpoints, the in-memory ledger is empty
    assert all(v == ("not_started", None, None, None) for v in (await states()).values())
    runner.IDEMPOTENCY.clear()  # the restart lost the in-memory idempotency keys as well
    await seed.seed()
    again = await states()
    assert without_threads(again) == without_threads(first)
    assert all(again[k][1] != first[k][1] for k in TARGET)  # fresh closes, not the stale checkpoints


async def test_when_a_cached_post_hides_the_ledger_reset_the_seed_says_so_and_the_listing_stays_honest(caplog):
    """The tool runner's idempotency keys outlive the ledger (docs/CLOSE.md, "What is not real"): the fresh close's post
    returns the cached success and posts nothing. The month must not show as closed, and the seed must say why."""
    saver = wire(MemoryLedger())
    await seed.seed()
    wire(MemoryLedger(), saver)
    with caplog.at_level(logging.WARNING, logger=seed.__name__):
        await seed.seed()
    assert (await states())[("acme-us", "2026-05")][0] == "not_started"
    assert "acme-us 2026-05" in caplog.text and "idempotency" in caplog.text


# ---------- when it runs ----------
@pytest.mark.parametrize(
    "mode,backend,reason",
    [
        ("local", "fake", None),
        ("aws", "fake", "HR_MODE is aws, not local"),
        ("aws", "bedrock", "HR_MODE is aws, not local"),
        ("local", "bedrock", "HR_MODEL_BACKEND is bedrock"),
        ("local", "anthropic", "HR_MODEL_BACKEND is anthropic"),
    ],
)
def test_start_up_seeds_only_in_local_mode_with_the_offline_model(monkeypatch, mode, backend, reason):
    monkeypatch.setattr(settings, "hr_mode", mode)
    monkeypatch.setattr(settings, "hr_model_backend", backend)
    assert (seed.skip_reason() or "").startswith(reason or "") and bool(seed.skip_reason()) == bool(reason)


async def test_start_up_schedules_the_seed_in_the_background_and_never_in_a_deployed_mode(monkeypatch, caplog):
    ran: list[str] = []

    async def fake_seed() -> list:
        ran.append("seed")
        return []

    monkeypatch.setattr(seed, "seed", fake_seed)
    monkeypatch.setattr(settings, "hr_model_backend", "fake")
    monkeypatch.setattr(settings, "hr_mode", "aws")
    with caplog.at_level(logging.INFO, logger=seed.__name__):
        assert REAL_AT_STARTUP() is None
    assert "not seeding" in caplog.text and ran == []
    monkeypatch.setattr(settings, "hr_mode", "local")
    task = REAL_AT_STARTUP()
    assert task is not None
    await task
    assert ran == ["seed"]


def test_the_api_lifespan_runs_the_seed_in_local_mode(monkeypatch):
    from fastapi.testclient import TestClient
    from finance_agents import db
    from finance_agents.api import app as api

    ran: list[str] = []

    async def fake_seed() -> list:
        ran.append("seed")
        await asyncio.sleep(0)
        return []

    async def _noop(*a, **kw):
        return None

    monkeypatch.setattr(db, "pool", _noop)
    monkeypatch.setattr(db, "close_pool", _noop)
    monkeypatch.setattr(api.filing_wiring, "startup", _noop)
    monkeypatch.setattr(api.filing_wiring, "shutdown", _noop)
    monkeypatch.setattr(wiring, "startup", _noop)
    monkeypatch.setattr(wiring, "shutdown", _noop)
    monkeypatch.setattr(seed, "at_startup", REAL_AT_STARTUP)
    monkeypatch.setattr(seed, "seed", fake_seed)
    monkeypatch.setattr(settings, "hr_mode", "local")
    monkeypatch.setattr(settings, "hr_model_backend", "fake")
    with TestClient(api.app):
        for _ in range(100):  # the seed runs in the background: start-up does not wait for it
            if ran:
                break
            time.sleep(0.01)
    assert ran == ["seed"]


# ---------- the command line ----------
def test_the_cli_seeds_offline_and_prints_each_month(monkeypatch):
    from finance_agents.close import cli
    from typer.testing import CliRunner

    async def _noop(*a, **kw):
        return None

    monkeypatch.setattr(wiring, "startup", _noop)  # never the developer's Postgres from a test
    monkeypatch.setattr(wiring, "shutdown", _noop)
    monkeypatch.setattr(settings, "hr_ledger_url", "")
    monkeypatch.setattr(ledger, "_ledger", None)  # a fresh in-memory ledger, as a new process has
    result = CliRunner().invoke(cli.app, ["seed"])
    assert result.exit_code == 0, result.output
    assert "acme-retail 2026-09: seeded open" in result.output and "acme-us 2026-05: seeded closed" in result.output
    assert "offline stand-in model" in result.output
