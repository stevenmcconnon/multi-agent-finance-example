"""The committed months of every demo entity and a sample of generated months, closed through the real graph against
the Go ledger service.

tests/test_close_demo_months.py and tests/test_close_generated_months.py run the same months against the in-memory
ledger. This file replays them with the HTTP adapter (delegated tokens, the service's own rules) so a rule only one
ledger enforces cannot hide behind the other. It runs when LEDGER_TEST_URL is set (the service is started by its
owner: `make test-ledger-months`, or CI) and skips otherwise.

The Go service keeps its journal in memory for as long as it runs and a closed period stays closed, so every test
closes its month under a fresh organization (the ledger's tenant); the books are served as `acme`'s through a
wrapper, so the figures, the planted items and the expected outcomes are exactly the in-memory tests'.

In production: a ledger on Postgres per tenant, closed periods persisted.
In this demo: one in-memory Go process shared by the whole session, because the demo needs no durability.
"""

from __future__ import annotations

import os
import random
import uuid

import pytest
from finance_agents.close import feedback, generated_months, service, wiring
from finance_agents.close.demo_data import demo_source
from finance_agents.close.ledger import HttpLedger
from finance_agents.close.tools import close_registry
from finance_agents.contracts import Principal
from finance_agents.gateway import FakeGateway
from langgraph.checkpoint.memory import MemorySaver
from test_close_demo_entities import EXPECTED as ENTITY_EXPECTED
from test_close_demo_months import ENTITY, EXPECTED, PERIODS
from test_close_generated_months import ENTRY_KIND, GENERATED

pytestmark = pytest.mark.skipif(not os.environ.get("LEDGER_TEST_URL"), reason="LEDGER_TEST_URL not set")


def _generated_sample() -> list[str]:
    """Six generated months: the first generated December, the first month that plants nothing, four others."""
    december = next(p for p in GENERATED if p.endswith("-12"))
    clean = next(p for p in GENERATED if not generated_months.planted_items(ENTITY, p))
    others = [p for p in GENERATED if p not in (december, clean)]
    return [december, clean, *random.Random(2026).sample(others, 4)]


@pytest.fixture(autouse=True)
def quiet_feedback(monkeypatch, tmp_path):
    """Rejections in these tests go to a temporary file, not data/close_feedback.jsonl."""
    monkeypatch.setattr(feedback, "FEEDBACK_FILE", tmp_path / "rejections.jsonl")


@pytest.fixture(autouse=True)
def reset_graph():
    yield
    wiring.configure()


def tenant() -> tuple[Principal, Principal]:
    """Alice (analyst) and carol (admin) of a fresh organization, so no earlier close can touch this ledger state."""
    org = uuid.uuid4()
    slug = f"acme-{org.hex[:12]}"
    return (
        Principal(user_id="alice", org_id=org, org_slug=slug, groups=["finance", "analysts"], roles=["analyst"]),
        Principal(user_id="carol", org_id=org, org_slug=slug, groups=[], roles=["admin"]),
    )


def wire_http() -> None:
    def books(principal: Principal, entity: str, period: str):  # the fresh org reads acme's books
        return demo_source(principal.model_copy(update={"org_slug": "acme"}), entity, period)

    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=books, ledger=HttpLedger(os.environ["LEDGER_TEST_URL"])),
        checkpointer=MemorySaver(),
        books=books,
    )


async def close_once(alice: Principal, carol: Principal, period: str) -> tuple[dict, dict]:
    started = await service.start_close(alice, ENTITY, period, f"h-{uuid.uuid4().hex}")
    assert started["status"] == "awaiting_approval", started.get("report", {}).get("reason")
    package = started["package"]
    return package, await service.decide(carol, started["thread_id"], [e["id"] for e in package["entries"]])


def kinds(package: dict) -> set[str]:
    return {e["source"].split(":")[0] for e in package["entries"]}


@pytest.mark.parametrize("period", PERIODS)
async def test_each_committed_month_reaches_its_outcome_on_the_go_ledger(period):
    alice, carol = tenant()
    wire_http()
    for want_kinds, timing, people, status in EXPECTED[period]:
        package, done = await close_once(alice, carol, period)
        assert kinds(package) == want_kinds
        assert (len(package["timing"]), len(package["needs_a_person"])) == (timing, people)
        assert done["status"] == status, done["report"]["reason"]
        assert done["report"]["trial_balance_sums_to_zero"]


async def test_december_closes_the_year_on_its_second_run_on_the_go_ledger():
    alice, carol = tenant()
    wire_http()
    _, first = await close_once(alice, carol, "2026-12")
    assert first["status"] == "open" and "year_end_closing_required" in first["report"]["reason"]
    second, done = await close_once(alice, carol, "2026-12")
    assert kinds(second) == {"year_end_closing"} and done["status"] == "closed"
    # A third run replays the stored closing entry (same id, same source and memo) and finds nothing to propose.
    again, done = await close_once(alice, carol, "2026-12")
    assert again["entries"] == [] and done["status"] == "closed"


@pytest.mark.parametrize("entity,period", [(e, p) for e, months in ENTITY_EXPECTED.items() for p in months])
async def test_each_month_of_the_other_entities_reaches_its_outcome_on_the_go_ledger(entity, period):
    """acme-retail and acme-labs with the hand-written decision: carol rejects the entry named, approves the rest."""
    alice, carol = tenant()
    wire_http()
    want_kinds, timing, people, reject, status = ENTITY_EXPECTED[entity][period]
    started = await service.start_close(alice, entity, period, f"h-{uuid.uuid4().hex}")
    package = started["package"]
    rejected = {e["id"]: "rejected in the test" for e in package["entries"] if e["source"] == reject}
    approved = [e["id"] for e in package["entries"] if e["id"] not in rejected]
    done = await service.decide(carol, started["thread_id"], approved, rejected)
    assert kinds(package) == want_kinds and bool(rejected) == bool(reject)
    assert (len(package["timing"]), len(package["needs_a_person"])) == (timing, people)
    assert done["status"] == status, done["report"]["reason"]


async def test_the_blocked_month_is_blocked_on_the_go_ledger():
    alice, _ = tenant()
    wire_http()
    out = await service.start_close(alice, "acme-retail", "2026-11", f"h-{uuid.uuid4().hex}")
    assert out["status"] == "blocked"


@pytest.mark.parametrize("period", _generated_sample())
async def test_a_generated_month_closes_on_the_go_ledger(period):
    alice, carol = tenant()
    wire_http()
    items = generated_months.planted_items(ENTITY, period)
    for run in range(2):
        package, done = await close_once(alice, carol, period)
        adjusting = {ENTRY_KIND[i] for i in items if i in ENTRY_KIND}
        want = adjusting if run == 0 and adjusting else {"year_end_closing"} if period.endswith("-12") else set()
        assert kinds(package) == want, (period, items, run)
        timing = {"outstanding_check", "deposit_in_transit"} & set(items)
        assert {f["kind"] for f in package["timing"]} == timing, (period, items)
        assert [f["kind"] for f in package["needs_a_person"]] == (
            ["amount_mismatch"] if "amount_difference" in items else []
        )
        if done["status"] == "closed":
            break
        assert period.endswith("-12") and "year_end_closing_required" in done["report"]["reason"], (period, done)
    assert done["status"] == "closed", (period, done["report"]["reason"])


def test_the_sample_holds_a_december_and_a_month_that_plants_nothing():
    sample = _generated_sample()
    assert len(sample) == 6 and sample[0].endswith("-12")
    assert generated_months.planted_items(ENTITY, sample[1]) == []
