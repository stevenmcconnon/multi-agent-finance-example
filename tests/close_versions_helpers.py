"""Shared offline wiring for the version and run-log tests: principals, `setup`, `pin` and the reset fixture."""

from __future__ import annotations

from uuid import UUID

import pytest
from finance_agents.close import anomaly, runlog, versions, wiring
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry, demo_source
from finance_agents.contracts import Principal
from finance_agents.gateway import FakeGateway
from langgraph.checkpoint.memory import MemorySaver

ORG = UUID("00000000-0000-0000-0000-000000000001")
OTHER = UUID("00000000-0000-0000-0000-000000000002")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
ENTITY, PERIOD = "acme-us", "2026-11"
ALL = lambda: set(versions.VERSIONS)  # noqa: E731 the regression gate cleared everything


def setup(source=demo_source) -> None:
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=source, ledger=MemoryLedger()),
        checkpointer=MemorySaver(),
        books=source,
    )


@pytest.fixture(autouse=True)
def reset():
    yield
    wiring.configure()
    versions.configure()
    runlog.configure()
    anomaly.configure()


def pin(version: str, org: UUID = ORG) -> None:
    versions.configure(versions.Rollout(pins={str(org): version}), ALL)
