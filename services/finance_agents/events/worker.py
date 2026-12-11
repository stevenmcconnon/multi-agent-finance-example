"""The worker: one message in, one decision out. See docs/adr/0014-events-start-the-close.md.

  invalid envelope / unknown version  -> poison: never acked; returned at once, so the queue's redrive policy moves it
                                         to the dead-letter queue after `max_receives` (this is what SQS does)
  unknown or revoked user, a role that may not start a close, a period already closed
                                      -> refused: acked and recorded; retrying cannot change the answer
  ledger or network failure, timeout, any unexpected error
                                      -> returned with exponential backoff; the queue dead-letters it at the limit
  event id or period already handled  -> duplicate: acked, nothing started
  otherwise                           -> the close starts under the deterministic thread id, then the ack

Delivery is at least once and unordered, so the ack comes LAST and the start is idempotent. The Principal is rebuilt
from the event's ids when the message is handled, never from the event's age.

In production: the start is a Temporal client call (`close.workflow.start`, workflow id = the thread id below, so
    Temporal itself refuses a second start), the processed-event ledger is a conditional write in a table with a
    time-to-live longer than the queue's retention, and the directory is the identity provider.
In this demo: `service.start_close` runs in this process, the ledger is a dict, and the directory is the seeded
    identities in close/workflow.py, because the demo must run with no Temporal server, table or cloud account.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import Any

from opentelemetry.propagate import extract
from opentelemetry.trace import Link, get_current_span

from ..authz import audit
from ..close import service
from ..close import workflow as wf
from ..contracts import Principal
from ..harness import runner
from ..harness.runner import TransientError
from ..observability.otel import get_tracer
from . import metrics
from .envelope import BooksReady, Poison, parse
from .queue import MemoryQueue, Message, Queue

log = logging.getLogger(__name__)
Starter = Callable[[Principal, str, str, str], Awaitable[dict[str, Any]]]
# The tool the close calls first (close/graph.py `bank`): whoever may not run it may not start a close. The same
# authorizer and policy the graph uses, asked BEFORE the start so a refused person leaves no thread behind.
FIRST_CLOSE_TOOL = "tool:bank_reconciliation"
BACKOFF_CAP = 300
AUDITED = {"refused", "dead_lettered"}  # one `event` audit row each: ids and status words, never the payload


@dataclass(frozen=True)
class Record:
    message_id: str
    event_id: str
    outcome: str
    reason: str
    receive_count: int
    detail: str  # an exception type or a status word, never the payload


class Worker:
    def __init__(
        self,
        queue: Queue,
        *,
        start: Starter | None = None,
        max_receives: int = 5,
        backoff_base: float = 5,
        handler_timeout: float = 300,
        wait_seconds: int = 20,
    ):
        self.queue, self.max_receives, self.backoff_base = queue, max_receives, backoff_base
        self.handler_timeout, self.wait_seconds = handler_timeout, wait_seconds
        # checkpointer: this process's MemorySaver (events/cli.py never calls startup()); table in close/wiring.py
        # what a start does with a thread that already exists: the `start_close` state table in close/service.py
        self.start: Starter = start or service.start_close
        # shortcut: a process-local ledger and log; two workers would each hold their own. Upgrade to a conditional
        # write in a shared table before running more than one worker (ADR 0014).
        self.processed: dict[str, str] = {}
        self.log: deque[Record] = deque(maxlen=1000)

    # ---- one message ----
    async def handle(self, m: Message) -> str:
        """Settle one message: ack it, or return it to the queue. Returns the outcome."""
        out, ev = await self._handle(m)
        if out in AUDITED:  # a person may ask later why nothing started; the metrics only count it
            rec = self.log[-1]
            thread = wf.workflow_id(str(ev.org_id), ev.entity, ev.period) if ev else None
            # org_id stays a UUID object: the audit redactor reads a string of zeros as a card number
            await audit.record("event", None, {**asdict(rec), "org_id": ev.org_id if ev else None}, thread)
        return out

    async def _handle(self, m: Message) -> tuple[str, BooksReady | None]:
        metrics.RECEIVED.inc()
        try:
            ev = parse(m.body)
        except Poison as p:
            return self._fail(m, "-", p.reason, "poison"), None
        carrier = extract(m.attributes)
        sc = get_current_span(carrier).get_span_context()
        thread_id = wf.workflow_id(str(ev.org_id), ev.entity, ev.period)
        with get_tracer("finance_agents.events").start_as_current_span(
            "close.event.handle",
            links=[Link(sc)] if sc.is_valid else None,
            attributes={"messaging.system": "aws_sqs", "messaging.message.id": m.id, "close.thread_id": thread_id},
        ) as span:
            try:
                outcome, reason = await asyncio.wait_for(self._process(ev, thread_id), self.handler_timeout)
            except (TransientError, TimeoutError, ConnectionError) as exc:
                out = self._fail(m, str(ev.event_id), "transient", type(exc).__name__)
            except Exception as exc:  # a bug must not kill the worker or loop forever: retry, then dead-letter
                log.exception("events.unexpected event=%s", ev.event_id)
                out = self._fail(m, str(ev.event_id), "internal", type(exc).__name__)
            else:
                self._settle(m, str(ev.event_id), outcome, reason)
                out = outcome
            span.set_attribute("close.event.outcome", out)
            return out, ev

    async def _process(self, ev: BooksReady, thread_id: str) -> tuple[str, str]:
        who = await self._principal(ev)
        if isinstance(who, str):
            return "refused", who
        if str(ev.event_id) in self.processed:
            return "duplicate", "none"
        existing = (await service.status(who, thread_id))["status"]
        if existing == "closed":
            return "refused", "period_closed"
        # A failed run drafted nothing and start_close replaces it, so it is not a duplicate.
        if existing not in ("unknown", "failed"):  # running, waiting for approval, blocked or open
            self.processed[str(ev.event_id)] = existing
            return "duplicate", "none"
        out = await self.start(who, ev.entity, ev.period, thread_id)
        self.processed[str(ev.event_id)] = out["status"]
        return "started", "none"

    async def _principal(self, ev: BooksReady) -> Principal | str:
        """The user as they are NOW (the same lookup, and the same demo shortcut, as close/workflow.py), then the
        policy's answer. Returns the refusal reason instead when there is no principal."""
        who = wf.DIRECTORY.get(ev.requested_by)
        if who is None or who.org_id != ev.org_id:
            return "unknown_principal"
        decision = await runner.authorizer().decide(who, FIRST_CLOSE_TOOL, f"Org::{who.org_id}")
        return who if decision.allow else "not_permitted"

    # ---- settling ----
    def _settle(self, m: Message, event_id: str, outcome: str, reason: str) -> None:
        self._record(m, event_id, outcome, reason, "")
        self.queue.ack(m)  # last: a crash before this line means a redelivery, which is a duplicate

    def _fail(self, m: Message, event_id: str, reason: str, detail: str) -> str:
        last = m.receive_count >= self.max_receives
        outcome = "dead_lettered" if last else "retried"
        # The final receive is not deleted either: the queue moves it to the dead-letter queue on the next receive.
        delay = 0 if last or reason not in {"transient", "internal"} else self._backoff(m.receive_count)
        self._record(m, event_id, outcome, reason, detail)
        self.queue.nack(m, delay)
        return outcome

    def _record(self, m: Message, event_id: str, outcome: str, reason: str, detail: str) -> None:
        metrics.observe(outcome, reason)
        self.log.append(Record(m.id, event_id, outcome, reason, m.receive_count, detail))
        log.info("events.%s reason=%s message=%s receive=%d", outcome, reason, m.id, m.receive_count)

    def _backoff(self, receive_count: int) -> int:
        # shortcut: no jitter, so a burst of failures retries together; add full jitter before a large fleet.
        return int(min(self.backoff_base * 2 ** (receive_count - 1), BACKOFF_CAP))

    # ---- the loop ----
    async def run(
        self,
        stop: asyncio.Event,
        *,
        until_idle: bool = False,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        """Poll until `stop` is set (or, with `until_idle`, until the queue is empty).

        On stop the message being handled is finished and acked; the rest of the batch is returned at once with
        `nack(0)`, so another worker takes them now instead of after the visibility timeout. Nothing is dropped."""
        while not stop.is_set():
            batch = await asyncio.to_thread(self.queue.receive, 10, 0 if until_idle else self.wait_seconds)
            self.publish_gauges()
            if not batch and until_idle:
                wait = self.queue.next_visible_in() if isinstance(self.queue, MemoryQueue) else None
                if wait is None:
                    return
                await sleep(wait)
                continue
            for m in batch:
                if stop.is_set():
                    self.queue.nack(m, 0)
                else:
                    await self.handle(m)

    def publish_gauges(self) -> None:
        if not isinstance(self.queue, MemoryQueue):
            return  # shortcut: SQS publishes these to CloudWatch itself (metrics.py)
        for name, q in (("main", self.queue), ("dead_letter", self.queue.dead_letter)):
            if q is not None:
                metrics.QUEUE_DEPTH.labels(name).set(q.depth())
                metrics.OLDEST_AGE.labels(name).set(q.oldest_age())
