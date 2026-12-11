"""The demo's lived-in state: `seed` closes earlier months through the production path, so the period list shows
history instead of every month "not started"; `skip_reason` and `at_startup` decide whether the API does it at boot.

`PLAN` is what each entity should look like: older months closed (alice prepares, carol approves), one month decided
with an entry rejected (carol's note in `REJECTIONS`; a rejected entry stays a draft, so that month stays open), one
month waiting for carol, and the newest months not started. acme-us keeps August, November and December (and
everything after July) not started: the owner closes those live.

Every close goes through `service.start_close` and `service.decide` as the demo's own alice and carol (close/cli.py
`PEOPLE`): the checks, the ledger's rules, the audit rows and the feedback loop all run as for a person. Nothing is
written to a checkpoint or the ledger directly.

Idempotent by the month's listed state (close/period_state.py): a month that is not `not_started` is kept, whatever it
is, so a second run changes nothing and a month the owner moved on is never touched. A stale month (its close's
entries are gone from a ledger that restarted) lists as not started, so the seed closes it again under a new thread id.
If it still lists as not started after that, the seed logs why: the tool runner's idempotency keys live in Postgres and
outlive an in-memory ledger, so a repeated post returns the cached success and posts nothing (docs/CLOSE.md, "What is
not real").

    In production: no seed; real history comes from real closes.
    In this demo: the API seeds itself in local mode with the offline stand-in model, because a visitor should see a
        workspace with history, and that must cost nothing and never touch a deployed environment.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Literal

from ..config import settings
from . import period_state, service
from .cli import PEOPLE

log = logging.getLogger(__name__)

Target = Literal["closed", "rejected", "awaiting"]
PLAN: tuple[tuple[str, str, Target], ...] = (  # oldest first in each entity; the first close of each posts an entry
    ("acme-us", "2026-05", "closed"),
    ("acme-us", "2026-06", "closed"),
    ("acme-us", "2026-07", "closed"),
    ("acme-retail", "2026-07", "closed"),
    ("acme-retail", "2026-08", "closed"),
    ("acme-retail", "2026-09", "rejected"),
    ("acme-retail", "2026-10", "awaiting"),
    ("acme-labs", "2026-09", "closed"),
    ("acme-labs", "2026-10", "rejected"),
    ("acme-labs", "2026-11", "awaiting"),
)
REJECTIONS: dict[tuple[str, str], tuple[str, str]] = {  # (entity, period) -> (the entry's source, carol's note)
    ("acme-retail", "2026-09"): (
        "unposted_invoice:INV4471",
        "Duplicate of INV-4471, posted on the 9th for the same $1,850.00; Lane & Pike emailed the bill twice. "
        "Delete INV4471 from payables.",
    ),
    ("acme-labs", "2026-10"): (
        "unposted_invoice:QH-2290",
        "Billed to Acme US, not Acme Labs: the instruments went to the parent. Move QH-2290 to Acme US payables.",
    ),
}
WANT = {"closed": "closed", "rejected": "open", "awaiting": "awaiting_approval"}


async def _states() -> dict[tuple[str, str], str]:
    found = await period_state.listing(PEOPLE["alice"])
    return {(e["entity"], p["period"]): p["state"] for e in found["entities"] for p in e["periods"]}


async def _close(entity: str, period: str, target: Target) -> None:
    thread = f"seed-{entity}-{period}-{uuid.uuid4().hex[:8]}"
    out = await service.start_close(PEOPLE["alice"], entity, period, thread)
    if out["status"] != "awaiting_approval" or target == "awaiting":
        return
    source, note = REJECTIONS.get((entity, period), ("", ""))
    entries = out["package"]["entries"]
    rejected = {e["id"]: note for e in entries if e["source"] == source}
    await service.decide(PEOPLE["carol"], thread, [e["id"] for e in entries if e["id"] not in rejected], rejected)


async def seed() -> list[tuple[str, str, str]]:
    """(entity, period, "kept" | "seeded <state>") for each month of `PLAN`, in order."""
    before = await _states()
    ran = []
    for entity, period, target in PLAN:
        if before.get((entity, period)) != "not_started":
            continue
        try:
            await _close(entity, period, target)
            ran.append((entity, period))
        except Exception:  # one month that cannot be seeded never stops the others, or the API's start-up
            log.exception("close seed: %s %s could not be seeded", entity, period)
    after = await _states()
    for entity, period, target in PLAN:
        if (entity, period) in ran and after.get((entity, period)) != WANT[target]:
            log.warning(
                "close seed: %s %s is %s after seeding, not %s. The ledger does not hold what the close posted: if "
                "the ledger restarted while the tool runner's idempotency keys survived in Postgres, the post returned "
                "the cached success and posted nothing; restart both, or clear the idempotency keys",
                entity,
                period,
                after.get((entity, period)),
                WANT[target],
            )
    return [(e, p, f"seeded {after.get((e, p))}" if (e, p) in ran else "kept") for e, p, _ in PLAN]


def skip_reason() -> str | None:
    """Why the API should not seed at start-up, or None when it should."""
    if settings.hr_mode != "local":
        return f"HR_MODE is {settings.hr_mode}, not local: a deployed API is never seeded"
    if settings.hr_model_backend != "fake":
        # The gateway is one per process, so the seed cannot use the stand-in without also answering a person's close
        # with it; skipping costs nothing. `make close-seed` runs in its own process with the stand-in.
        return f"HR_MODEL_BACKEND is {settings.hr_model_backend}: the seed's closes would call a paid model"
    return None


async def _seed_in_background() -> None:
    started = time.perf_counter()
    try:
        done = await seed()
    except Exception:
        log.exception("close seed failed; the API runs on without it")
        return
    seeded = [f"{e} {p}" for e, p, what in done if what != "kept"]
    log.info("close seed: %.2fs, seeded %s", time.perf_counter() - started, ", ".join(seeded) or "nothing (all kept)")


def at_startup() -> asyncio.Task[None] | None:
    """Called by the API's lifespan once the checkpointer is open. Schedules `seed` in the background, so start-up does
    not wait for it, and returns the task (the lifespan cancels it at shutdown); None, with the reason logged, when
    `skip_reason` says not to."""
    if reason := skip_reason():
        log.info("close seed: not seeding at start-up: %s", reason)
        return None
    return asyncio.get_running_loop().create_task(_seed_in_background())
