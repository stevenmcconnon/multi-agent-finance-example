"""Shared offline wiring for the filing_* tests: fixed chunks, retriever, fact store, spy gateway, `wired` fixture."""

from __future__ import annotations

import uuid
from datetime import date
from uuid import UUID

import pytest
from finance_agents.authz import audit
from finance_agents.contracts import Chunk, Fact, Principal, RetrievalResult
from finance_agents.filing_assistant import wiring
from finance_agents.gateway import FakeGateway
from finance_agents.harness import runner
from finance_agents.harness.registry import ToolRegistry
from finance_agents.harness.tools import CalculatorTool, CreateTicketTool, FactsSqlTool, SearchDocumentsTool
from langgraph.checkpoint.memory import MemorySaver

ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
BOB = Principal(user_id="bob", org_id=ORG, org_slug="acme", groups=["engineering"], roles=["viewer"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
DOC = uuid.uuid4()
CHUNKS = [
    Chunk(
        id=uuid.uuid4(),
        document_id=DOC,
        org_id=ORG,
        ordinal=i,
        section="Item 7",
        title="AAPL 10-K 2023",
        uri="https://www.sec.gov/x",
        version="1",
        score=0.9 - i / 10,
        content=text,
    )
    for i, text in enumerate(["Net sales rose 2 percent in fiscal 2023. Services grew.", "iPhone revenue was flat."])
]


class _Retriever:
    """Alice sees the fixed chunks; everyone else is authorized for nothing."""

    def __init__(self) -> None:
        self.calls = 0

    async def retrieve(self, req):
        self.calls += 1
        chunks = CHUNKS if req.principal.user_id == "alice" else []
        return RetrievalResult(chunks=chunks, candidate_count=len(chunks), acl_filtered=True, latency_ms=1)


class _Facts:
    """One fiscal-2023 fact per query; `rows` (period_end, value) replaces it for the two-period tests."""

    def __init__(self) -> None:
        self.calls = []
        self.rows = [(date(2023, 9, 30), 383_285_000_000)]

    async def query(self, principal, entity, concept, period_end=None):
        self.calls.append((entity, concept))
        return [
            Fact(
                id=uuid.uuid4(),
                document_id=DOC,
                entity=entity,
                concept=concept,
                period_start=end.replace(year=end.year - 1),
                period_end=end,
                value=value,
                unit="USD",
                # `fy` is the FILING's fiscal year in EDGAR data, the same on every row: never the filter.
                provenance={"uri": "https://www.sec.gov/x", "raw_text": "Total net sales 383,285", "fy": 2023},
            )
            for end, value in self.rows
        ]


class _SpyGateway(FakeGateway):
    def __init__(self) -> None:
        self.completions = 0

    async def complete(self, *a, **kw):
        self.completions += 1
        return await super().complete(*a, **kw)


@pytest.fixture(autouse=True)
def wired(monkeypatch):
    events = []

    async def sink(kind, principal, payload, thread_id):
        events.append((kind, payload, thread_id))

    monkeypatch.setattr(audit, "AUDIT_SINK", sink)
    monkeypatch.setattr(runner, "IDEMPOTENCY", {})
    runner._breakers.clear()
    gw, retriever, facts = _SpyGateway(), _Retriever(), _Facts()
    registry = ToolRegistry([SearchDocumentsTool(retriever), FactsSqlTool(facts), CalculatorTool(), CreateTicketTool()])
    wiring.configure(gateway=gw, registry=registry, checkpointer=MemorySaver())
    yield {"events": events, "gateway": gw, "retriever": retriever, "facts": facts}
    wiring.configure()
