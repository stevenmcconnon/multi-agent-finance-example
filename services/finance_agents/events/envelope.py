"""The one event that starts a close: the books for a period are ready (bank feed and payables cutoff landed).

Ids only: no token, no amount, no account. The consumer rebuilds the Principal from `requested_by` when it handles the
event, so a user revoked after the event was sent is refused. Strict validation: a wrong type is rejected, not coerced.
Adding a field means a new `schema_version`; a consumer that does not know the version dead-letters the message rather
than guessing (docs/adr/0014-events-start-the-close.md).
"""

from __future__ import annotations

import json
from typing import Literal
from uuid import UUID

from opentelemetry.propagate import inject
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from .queue import Queue

SCHEMA_VERSION = 1


class Poison(Exception):
    """A message no retry can fix. `reason` is one of the bounded labels in worker.Reason."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class BooksReady(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    event_id: UUID
    type: Literal["close.books_ready"]
    schema_version: Literal[1]
    org_id: UUID
    entity: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")
    period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    occurred_at: AwareDatetime
    requested_by: str = Field(pattern=r"^[A-Za-z0-9_.@-]{1,64}$")


def parse(body: str) -> BooksReady:
    """Raises Poison('invalid_envelope') or Poison('unknown_schema_version'). The version is read first: a newer
    producer's fields would otherwise be reported as a malformed message."""
    try:
        data = json.loads(body)
    except ValueError:
        raise Poison("invalid_envelope") from None
    if not isinstance(data, dict):
        raise Poison("invalid_envelope")
    if isinstance(data.get("schema_version"), int) and data["schema_version"] != SCHEMA_VERSION:
        raise Poison("unknown_schema_version")
    try:
        return BooksReady.model_validate_json(body)
    except ValidationError:  # the error text repeats the input; keep only the fact that it was malformed
        raise Poison("invalid_envelope") from None


def publish(queue: Queue, event: BooksReady) -> str:
    """The producer's whole job: one send. The W3C `traceparent` rides in the message attributes."""
    attributes: dict[str, str] = {}
    inject(attributes)
    return queue.send(event.model_dump_json(), attributes)
