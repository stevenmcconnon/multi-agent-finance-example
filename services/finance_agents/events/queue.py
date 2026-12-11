"""The queue port and its in-memory adapter.

`MemoryQueue` keeps the semantics of a standard Amazon Simple Queue Service (SQS) queue that tests and the worker rely
on: a received message is invisible for the visibility timeout; every receive counts; a message received `max_receives`
times without an ack is moved to the dead-letter queue (DLQ) by the queue, not by the consumer; a stale receipt cannot
ack. Order is not promised, as in a standard queue (here it happens to be arrival order).

In production: SQS (events/sqs.py), the redrive policy and encryption in infra/terraform/modules/queue.
In this demo: this class, because the demo must run with no cloud account.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Message:
    id: str
    body: str
    attributes: dict[str, str]
    receive_count: int  # this delivery included
    receipt: str  # names this delivery; a later delivery has another


class Queue(Protocol):
    def send(self, body: str, attributes: dict[str, str] | None = None) -> str: ...
    def receive(self, max_messages: int = 10, wait_seconds: int = 0) -> list[Message]: ...
    def ack(self, message: Message) -> None: ...
    def nack(self, message: Message, delay_seconds: int) -> None:
        """Make the message visible again after `delay_seconds` (0 = now). The receive count is kept."""
        ...

    def redrive(self) -> int:
        """On a dead-letter queue: move every message back to the queue it came from. Returns how many."""
        ...


@dataclass
class _Entry:
    id: str
    body: str
    attributes: dict[str, str]
    sent_at: float
    visible_at: float = 0.0
    receive_count: int = 0
    receipt: str = ""


class MemoryQueue:
    def __init__(
        self,
        *,
        visibility_timeout: float = 600,
        max_receives: int = 5,
        dead_letter: MemoryQueue | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.visibility_timeout, self.max_receives, self.dead_letter, self.clock = (
            visibility_timeout,
            max_receives,
            dead_letter,
            clock,
        )
        self._entries: list[_Entry] = []
        self._source: MemoryQueue | None = None
        if dead_letter is not None:
            dead_letter._source = self

    def send(self, body: str, attributes: dict[str, str] | None = None) -> str:
        entry = _Entry(str(uuid.uuid4()), body, dict(attributes or {}), self.clock())
        self._entries.append(entry)
        return entry.id

    def receive(self, max_messages: int = 10, wait_seconds: int = 0) -> list[Message]:
        # shortcut: no long polling, an empty queue returns at once; the SQS adapter long-polls.
        now, out = self.clock(), list[Message]()
        for e in list(self._entries):
            if len(out) == max_messages:
                break
            if e.visible_at > now:
                continue
            if self.dead_letter is not None and e.receive_count >= self.max_receives:
                self._entries.remove(e)  # the queue's own redrive policy, not the consumer's doing
                self.dead_letter._entries.append(_Entry(e.id, e.body, e.attributes, e.sent_at))
                continue
            e.receive_count += 1
            e.receipt = str(uuid.uuid4())
            e.visible_at = now + self.visibility_timeout
            out.append(Message(e.id, e.body, dict(e.attributes), e.receive_count, e.receipt))
        return out

    def _find(self, message: Message) -> _Entry | None:
        return next((e for e in self._entries if e.id == message.id and e.receipt == message.receipt), None)

    def ack(self, message: Message) -> None:
        if (e := self._find(message)) is not None:
            self._entries.remove(e)

    def nack(self, message: Message, delay_seconds: int) -> None:
        if (e := self._find(message)) is not None:
            e.visible_at = self.clock() + delay_seconds

    def redrive(self) -> int:
        if self._source is None:
            raise ValueError("only a dead-letter queue has a queue to redrive to")
        moved, self._entries = self._entries, []
        for e in moved:
            self._source._entries.append(_Entry(e.id, e.body, e.attributes, e.sent_at))
        return len(moved)

    # ---- what the worker's gauges and the demo read ----
    def depth(self) -> int:
        return len(self._entries)

    def peek(self) -> list[Message]:
        """What is queued, without receiving it (no visibility change, no count)."""
        return [Message(e.id, e.body, dict(e.attributes), e.receive_count, e.receipt) for e in self._entries]

    def oldest_age(self) -> float:
        return self.clock() - min((e.sent_at for e in self._entries), default=self.clock())

    def next_visible_in(self) -> float | None:
        """Seconds until some message can be received; None when the queue is empty."""
        now = self.clock()
        return max(0.0, min((e.visible_at for e in self._entries), default=now) - now) if self._entries else None
