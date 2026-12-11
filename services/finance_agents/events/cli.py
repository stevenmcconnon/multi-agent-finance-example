"""`python -m finance_agents.events demo | serve | redrive`.

`demo` runs offline on MemoryQueue with a fake clock, so backoff and visibility timeouts cost no real time.
`serve` and `redrive` talk to the SQS queues named by HR_EVENTS_QUEUE_URL and HR_EVENTS_DLQ_URL.

In production: `serve` is a service on Fargate with the worker's IAM role, stopped by SIGTERM at a deploy.
In this demo: `demo` is the only command exercised; `serve` and `redrive` were never run against AWS, because no AWS
    call may be made from this repository.
"""

from __future__ import annotations

import asyncio
import signal
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import typer

from ..authz import audit
from ..close import service
from ..close.cli import ORG
from ..config import settings
from ..harness import runner
from ..harness.runner import TransientError
from .envelope import BooksReady, publish
from .queue import MemoryQueue
from .sqs import SqsQueue
from .worker import Worker

app = typer.Typer(no_args_is_help=True, help="Close event intake")
MAX_RECEIVES = 3


def _event(period: str, user: str, event_id: UUID | None = None) -> BooksReady:
    return BooksReady(
        event_id=event_id or uuid4(),
        type="close.books_ready",
        schema_version=1,
        org_id=ORG,
        entity="acme-us",
        period=period,
        occurred_at=datetime.now(UTC),
        requested_by=user,
    )


async def _demo() -> None:
    now = [0.0]
    dlq = MemoryQueue(clock=lambda: now[0])
    q = MemoryQueue(visibility_timeout=600, max_receives=MAX_RECEIVES, dead_letter=dlq, clock=lambda: now[0])
    ledger_up = [False]

    async def start(who: Any, entity: str, period: str, thread_id: str) -> dict[str, Any]:
        if period == "2026-10" and not ledger_up[0]:
            raise TransientError("ledger unreachable")
        return await service.start_close(who, entity, period, thread_id)

    worker = Worker(q, start=start, max_receives=MAX_RECEIVES, backoff_base=10)

    async def pass_time(seconds: float) -> None:
        now[0] += seconds

    good = _event("2026-11", "alice")
    labels = {
        publish(q, good): "good event (alice, 2026-11)",
        publish(q, good): "same event delivered twice",
        q.send("{this is not json"): "poison (not JSON)",
        publish(q, _event("2026-09", "bob")): "viewer bob asks for 2026-09",
        publish(q, _event("2026-10", "alice")): "alice, 2026-10, ledger down",
    }

    def report(title: str) -> None:
        by_message: dict[str, list[Any]] = {}
        for r in worker.log:
            by_message.setdefault(r.message_id, []).append(r)
        typer.echo(f"\n{title}\n{'message':<34}{'deliveries':>11}  {'final outcome':<14}{'reason'}")
        for mid, label in labels.items():
            rs = by_message.get(mid, [])
            last = rs[-1] if rs else None
            typer.echo(f"{label:<34}{len(rs):>11}  {(last.outcome if last else '-'):<14}{last.reason if last else '-'}")

    await worker.run(asyncio.Event(), until_idle=True, sleep=pass_time)
    report("After the worker ran until idle")
    typer.echo(f"\nDead-letter queue: {dlq.depth()} message(s)")
    for m in dlq.peek():
        last = [r for r in worker.log if r.message_id == m.id][-1]
        typer.echo(f"  {labels[m.id]:<34} last reason: {last.reason} ({last.detail})")

    ledger_up[0] = True  # the ledger is back; now the dead-lettered messages go home
    typer.echo(f"\nRedrive: {dlq.redrive()} message(s) moved back to the main queue")
    worker.log.clear()
    await worker.run(asyncio.Event(), until_idle=True, sleep=pass_time)
    report("After the redrive (the poison message fails the same way and is dead-lettered again)")
    typer.echo(f"\nDead-letter queue: {dlq.depth()} message(s)")


@app.command()
def demo() -> None:
    """Five messages through a simulated queue: good, duplicate, poison, a viewer, and a ledger outage."""

    async def sink(*_: Any) -> None:
        return None

    audit.AUDIT_SINK = sink
    runner.IDEMPOTENCY = {}
    typer.echo("offline: memory queue, fake clock, audit and idempotency in memory")
    asyncio.run(_demo())


def _sqs(url: str) -> SqsQueue:
    if not url:
        raise typer.BadParameter("set HR_EVENTS_QUEUE_URL and HR_EVENTS_DLQ_URL")
    return SqsQueue(url, region=settings.aws_region)


@app.command()
def serve() -> None:
    """Poll the queue until SIGTERM; the message in flight is finished first."""

    async def main() -> None:
        stop = asyncio.Event()
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
        await Worker(_sqs(settings.hr_events_queue_url)).run(stop)

    asyncio.run(main())


@app.command()
def redrive() -> None:
    """After a fix: move every dead-lettered message back to the main queue and say how many."""
    typer.echo(f"{_sqs(settings.hr_events_dlq_url).redrive()} message(s) sent back (SQS counts are approximate)")
