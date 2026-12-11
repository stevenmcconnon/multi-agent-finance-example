"""Shared offline wiring for the close_* tests: the principals, `setup` (graph wiring), fixtures and `_LaxVerifier`."""

from __future__ import annotations

import json
from uuid import UUID

import pytest
from finance_agents.close import feedback, wiring
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import (
    close_registry,
    demo_source,
)
from finance_agents.contracts import ModelRole, ModelUsage, Principal
from finance_agents.gateway import FakeGateway
from langgraph.checkpoint.memory import MemorySaver

ORG = UUID("00000000-0000-0000-0000-000000000001")
OTHER_ORG = UUID("00000000-0000-0000-0000-000000000002")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
BOB = Principal(user_id="bob", org_id=ORG, org_slug="acme", groups=["engineering"], roles=["viewer"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
ENTITY, PERIOD = "acme-us", "2026-11"
FEE, INVOICE, PREPAID = 3_500, 240_000, 330_000


def setup(source=demo_source, gateway=None, ledger=None) -> MemoryLedger:
    ledger = ledger or MemoryLedger()
    wiring.configure(
        gateway=gateway or FakeGateway(),
        registry=close_registry(books=source, ledger=ledger),
        checkpointer=MemorySaver(),
        books=source,
    )
    return ledger


@pytest.fixture(autouse=True)
def reset_graph():
    yield
    wiring.configure()


@pytest.fixture
def sink(monkeypatch, tmp_path):
    """Rejections go to a temp file; calling the fixture reads the rows written so far."""
    monkeypatch.setattr(feedback, "FEEDBACK_FILE", tmp_path / "rejections.jsonl")
    return lambda: [json.loads(line) for line in (tmp_path / "rejections.jsonl").read_text().splitlines()]


def amounts(entries: list[dict]) -> list[int]:
    return sorted(e["lines"][0]["debit_cents"] for e in entries)


def _changed(change):
    def source(principal, entity, period):
        books = demo_source(principal, entity, period)
        change(books)
        return books

    return source


class _LaxVerifier(FakeGateway):
    """A model that writes a figure the evidence does not hold, and a verifier that waves it through."""

    def __init__(self, draft: str) -> None:
        super().__init__()
        self.draft, self.evidence = draft, []

    async def complete(self, role, system, messages, **kwargs):
        if role == ModelRole.generate:
            self.evidence.append(messages[0]["content"])
            return self.draft, ModelUsage(model="made-up")
        if role == ModelRole.verify:
            return '{"grounded": true, "confidence": 0.99, "unsupported_claims": []}', ModelUsage(model="lax")
        return await super().complete(role, system, messages, **kwargs)
