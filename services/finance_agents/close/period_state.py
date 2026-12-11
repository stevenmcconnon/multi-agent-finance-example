"""Where each month's close stands, for the caller's organization: `listing`, the body of GET /close/periods.

It adds to each month of close/demo_data.py `listing` its `state` (not_started | awaiting_approval | open | closed),
the `thread_id` of the latest close a person can open, and who prepared and who decided it; and it adds the generated
months somebody has run. Nothing new is stored: the closes come from the checkpointer (close/service.py `closes`)
and each is checked against the ledger.

Which close: the latest of the entity and month that did not fail (a failed run drafted and posted nothing, and the
next start replaces it). Its status gives the state: awaiting approval; closed; open when it ended open (an entry
rejected or refused, or the year-end still needs its closing entry), was blocked, or stopped mid-run.

The ledger has the last word. Postgres keeps checkpoints across a restart while the in-memory ledger (and the Go
service, which also keeps its journal in memory) forgets everything at once. So:
  1. A close that left entries in the ledger (drafts, or postings) counts only while the ledger still holds every one
     of them, the posted ones as posted.
  2. A close that left no entry needs no proof when nothing it claims lives in the ledger (a package waiting with no
     entries, a blocked run). A CLEAN month that CLOSED did write to the ledger (the period is closed there) but left no
     row to look up: it counts only when another close of the same organization that finished no later than it passes
     rule 1, which proves the ledger has not restarted since.
  3. A close that fails 1 or 2 is stale: the month lists as not started, with no thread id, and the next start (a
     person's or the seed's, close/seed.py) runs a fresh close. A ledger that cannot be read proves nothing either.
shortcut: a clean month closed before any entry of its organization was posted cannot be proven and lists as not
    started (the demo seed always posts first); upgrade when the ledger answers whether a period is closed.

    In production: the ledger is durable and answers period status itself, and a read model indexes the closes.
    In this demo: the state is derived on each request from the checkpointer and checked against the ledger, because
        the demo's ledger forgets on restart and no new store is needed for a few dozen closes.

It deliberately serves no books (close/demo_data.py) and starts or decides nothing (close/service.py).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from ..contracts import Principal
from . import demo_data, service, wiring

log = logging.getLogger(__name__)
ACTOR = "agent:period-state"
STATE = {"awaiting_approval": "awaiting_approval", "closed": "closed"}  # anything else that did not fail is open
NOT_STARTED = {"state": "not_started", "thread_id": None, "prepared_by": None, "decided_by": None}


async def _held(principal: Principal, entity: str, period: str) -> dict[str, str] | None:
    """The ledger's entries for the month, id -> status; None when the ledger cannot be read (it proves nothing)."""
    try:
        return {e.id: e.status for e in await wiring._ldg().entries(principal, ACTOR, entity, period)}
    except Exception as exc:  # any failure to read means "not confirmed", never a failed listing
        log.warning("period state: ledger unreadable for %s %s (%s)", entity, period, type(exc).__name__)
        return None


def _holds(close: dict[str, Any], held: dict[str, str] | None) -> bool:
    return (
        held is not None
        and all(i in held for i in close["drafted"])
        and all(held.get(i) == "posted" for i in close["posted"])
    )


async def _current(principal: Principal, entities: set[str]) -> dict[tuple[str, str], dict[str, Any]]:
    """(entity, period) -> its latest close that did not fail and the ledger still bears out."""
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for c in await service.closes(principal):  # newest first
        if c["status"] != "failed" and c["entity"] in entities:
            latest.setdefault((c["entity"], c["period"]), c)
    wrote = {k: c for k, c in latest.items() if c["drafted"] or c["posted"]}
    held = await asyncio.gather(*(_held(principal, *k) for k in wrote))
    proven = {k for k, rows in zip(wrote, held, strict=True) if _holds(wrote[k], rows)}
    proofs = [latest[k]["at"] for k in proven]

    def stands(k: tuple[str, str], c: dict[str, Any]) -> bool:
        if k in wrote:
            return k in proven
        return c["status"] != "closed" or any(at <= c["at"] for at in proofs)

    return {k: c for k, c in latest.items() if stands(k, c)}


def _state(close: dict[str, Any] | None) -> dict[str, Any]:
    if close is None:
        return dict(NOT_STARTED)
    return {
        "state": STATE.get(close["status"], "open"),
        "thread_id": close["thread_id"],
        "prepared_by": close["prepared_by"],
        "decided_by": close["decided_by"],
    }


async def listing(principal: Principal) -> dict[str, Any]:
    """GET /close/periods: each entity's months with where their close stands. Another organization gets
    {"entities": [], "generate": None} before any close is read."""
    menu = demo_data.listing(principal)
    if not menu["entities"]:
        return menu
    current = await _current(principal, {e["entity"] for e in menu["entities"]})
    for e in menu["entities"]:
        committed = {p["period"] for p in e["periods"]}
        for entity, period in sorted(current):
            source = demo_data.books_source(principal, entity, period)
            if entity == e["entity"] and period not in committed and source and source["kind"] == "generated":
                label = demo_data.label(period)
                e["periods"].append({"period": period, "label": label, "source": "generated", "note": source["note"]})
        e["periods"] = [
            {**p, **_state(current.get((e["entity"], p["period"])))}
            for p in sorted(e["periods"], key=lambda p: p["period"])
        ]
    return menu
