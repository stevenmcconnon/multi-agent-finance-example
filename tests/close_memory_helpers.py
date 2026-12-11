"""Shared offline wiring for the close_memory_* tests: principals, `fresh`, `month`, `close`, `without_memory`."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from finance_agents.authz import audit
from finance_agents.close import anomaly, memory, service, wiring
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry
from finance_agents.config import settings
from finance_agents.contracts import Principal
from finance_agents.gateway import FakeGateway
from langgraph.checkpoint.memory import MemorySaver

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals" / "close"))
from close_books import build  # noqa: E402  the scenario builder the evals use

ORG, OTHER = UUID("00000000-0000-0000-0000-000000000001"), UUID("00000000-0000-0000-0000-000000000002")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
ALICE_B = ALICE.model_copy(update={"org_id": OTHER, "org_slug": "globex"})
CAROL_B = CAROL.model_copy(update={"org_id": OTHER, "org_slug": "globex"})
NOTE = "Bank fees are booked by treasury on the card, not here."
FIELD = "from_earlier_closes"


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(settings, "hr_attention_scorer", "baseline")
    anomaly.configure()
    memory.configure(memory.InMemoryMemory())
    rows: list[dict] = []

    async def sink(kind, principal, payload, thread_id):
        rows.append({"kind": kind, "payload": payload})

    monkeypatch.setattr(audit, "AUDIT_SINK", sink)
    yield rows
    wiring.configure()
    anomaly.configure()
    memory.configure()


def month(fee: int, number: str, *, variance: bool = False) -> list[dict[str, Any]]:
    """A clean month with a bank fee the books lack and an unposted invoice from one vendor; amounts differ by month."""
    muts: list[dict[str, Any]] = [
        {"name": "add_bank_line", "date": "2026-11-29", "cents": -fee, "memo": "Monthly service fee"},
        {
            "name": "add_unposted_invoice",
            "number": number,
            "vendor": "Dunn & Co",
            "cents": 240_000 + fee,
            "expense_account": "6200",
        },
    ]
    return muts + ([{"name": "shift_prior_activity", "account": "6100", "cents": -300_000}] if variance else [])


async def close(
    muts, period, thread, *, reject: dict[str, str] | None = None, preparer=ALICE, approver=CAROL, decide=True
) -> tuple[dict, dict | None]:
    """The package at approval, and the report after the controller approves every entry except those in `reject`
    (entry source prefix -> note)."""
    source = lambda _p, _e, _per: build({"base": "clean", "mutations": muts})  # noqa: E731
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=source, ledger=MemoryLedger()),
        checkpointer=MemorySaver(),
        books=source,
    )
    started = await service.start_close(preparer, "acme-us", period, thread)
    package = started["package"]
    if not decide:
        return package, None
    rejected = {e["id"]: n for e in package["entries"] for p, n in (reject or {}).items() if e["source"].startswith(p)}
    done = await service.decide(
        approver, thread, [e["id"] for e in package["entries"] if e["id"] not in rejected], rejected
    )
    return package, done


def without_memory(package: dict) -> str:
    """The package with every memory field removed, as the bytes a client would receive."""
    p = copy.deepcopy(package)
    for item in (*p["entries"], *p["commentary"]):
        item.pop(FIELD, None)
    return json.dumps(p, sort_keys=True)
