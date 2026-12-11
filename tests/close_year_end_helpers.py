"""Shared offline wiring for the year-end tests: the principals, the December books and their mutations, and the
graph wiring and driver helpers the ledger and workflow files use."""

from __future__ import annotations

import sys
import uuid
from pathlib import Path
from uuid import UUID

import pytest
from finance_agents.close import books as bk
from finance_agents.close import service, wiring
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry
from finance_agents.contracts import Principal
from finance_agents.gateway import FakeGateway
from langgraph.checkpoint.memory import MemorySaver

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals" / "close"))  # the scenario builders live there
import close_books  # noqa: E402

ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
DANA = Principal(
    user_id="dana", org_id=ORG, org_slug="acme", groups=["finance"], roles=["admin"]
)  # may prepare and post
PERIOD = "2026-12"
RE = bk.RETAINED_EARNINGS


def december(*mutations: tuple) -> bk.Books:
    """The clean pinned month, moved to December, with named mutations applied."""
    b = close_books.clean_month()
    close_books.set_year_end(b, month=12, period=PERIOD)
    for fn, kwargs in mutations:
        fn(b, **kwargs)
    return b


INVOICE = (
    close_books.add_unposted_invoice,
    dict(number="INV-881", vendor="Dunn & Co", cents=240_000, expense_account="6200"),
)
ELAPSED = (
    close_books.add_prepaid_item,
    dict(memo="Harbor Print service contract", cents=120_000, expense_account="6200", service_end="2026-12-31"),
)
BLOCKER = (close_books.shift_bank_opening, dict(cents=5_000))


def lines(entry: dict) -> list[tuple[str, int, int]]:
    return sorted((x["account"], x["debit_cents"], x["credit_cents"]) for x in entry["lines"])


def wire(books: bk.Books, ledger: MemoryLedger) -> None:
    source = lambda _p, _e, _per: books.model_copy(deep=True)  # noqa: E731 a fresh copy per read
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=source, ledger=ledger),
        checkpointer=MemorySaver(),
        books=source,
    )


@pytest.fixture(autouse=True)
def reset_graph():
    yield
    wiring.configure()


async def run(who: Principal = ALICE) -> dict:
    return await service.start_close(who, "acme-us", PERIOD, f"ye-{uuid.uuid4()}")


async def approve_all(thread_out: dict, approver: Principal = CAROL) -> dict:
    return await service.decide(approver, thread_out["thread_id"], [e["id"] for e in thread_out["package"]["entries"]])
