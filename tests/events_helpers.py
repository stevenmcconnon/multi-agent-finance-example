"""Shared offline rig for the events_* tests: fake clock, event builder, stub books wiring and the worker `Rig`."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from finance_agents.close import service, wiring
from finance_agents.close import workflow as wf
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry, demo_source
from finance_agents.contracts import Principal
from finance_agents.events.envelope import BooksReady
from finance_agents.events.queue import MemoryQueue
from finance_agents.events.worker import Worker
from finance_agents.gateway import FakeGateway
from langgraph.checkpoint.memory import MemorySaver
from prometheus_client import REGISTRY

ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
BOB = Principal(user_id="bob", org_id=ORG, org_slug="acme", groups=["engineering"], roles=["viewer"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
ENTITY, PERIOD = "acme-us", "2026-11"
THREAD = wf.workflow_id(str(ORG), ENTITY, PERIOD)
MAX = 3


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def event(**kw) -> BooksReady:
    base = {
        "event_id": uuid4(),
        "type": "close.books_ready",
        "schema_version": 1,
        "org_id": ORG,
        "entity": ENTITY,
        "period": PERIOD,
        "occurred_at": "2026-12-01T06:00:00+00:00",
        "requested_by": "alice",
    }
    return BooksReady.model_validate({**base, **kw}, strict=False)


def sample(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


@pytest.fixture(autouse=True)
def books(monkeypatch):
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=demo_source, ledger=MemoryLedger()),
        checkpointer=MemorySaver(),
        books=demo_source,
    )
    monkeypatch.setattr(wf, "DIRECTORY", {"alice": ALICE, "bob": BOB, "carol": CAROL})
    yield
    wiring.configure()


class Rig:
    """A main queue with its dead-letter queue, and a worker whose start of the close is counted (and can be made to
    fail)."""

    def __init__(self, **worker_kw) -> None:
        self.clock = Clock()
        self.dlq = MemoryQueue(clock=self.clock)
        self.q = MemoryQueue(visibility_timeout=600, max_receives=MAX, dead_letter=self.dlq, clock=self.clock)
        self.starts: list[str] = []
        self.fail: list[BaseException] = []  # raised by the next starts, one each
        self.worker = Worker(self.q, start=self._start, max_receives=MAX, backoff_base=10, **worker_kw)

    async def _start(self, who, entity, period, thread_id):
        self.starts.append(thread_id)
        if self.fail:
            raise self.fail.pop(0)
        return await service.start_close(who, entity, period, thread_id)

    def send(self, ev: BooksReady | str) -> str:
        return self.q.send(ev if isinstance(ev, str) else ev.model_dump_json())

    async def pump(self) -> None:
        """Receive and handle once, then let the clock pass the longest backoff."""
        for m in self.q.receive():
            await self.worker.handle(m)
        self.clock.now += 600

    def reasons(self) -> list[tuple[str, str]]:
        return [(r.outcome, r.reason) for r in self.worker.log]
