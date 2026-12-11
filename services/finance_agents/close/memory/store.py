"""Where close memory rows live: the row, the port, and its two adapters. Nothing else.

Owns `Row`, the `MemoryStore` port, the in-memory and Postgres adapters (every statement filtered on the
organization), the choice of adapter (`current`, `configure`) and the shared row validation (`parse_rows`). It
deliberately does not decide what is worth remembering, clean text, match patterns, or check who may write or erase:
that is `service.py`.

In production: the Postgres adapter (table `close_memory`, db/migrations/0003_close_memory.sql) behind the same port.
In this demo: the in-memory adapter unless HR_CLOSE_MEMORY=postgres, because the close must run with the database down
(so memory lasts for one process unless that is set).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel, ValidationError

from ...config import settings

log = logging.getLogger(__name__)


class Row(BaseModel):
    """One remembered decision with its provenance."""

    org_id: UUID
    entity: str
    namespace: str
    key: str
    value: dict[str, Any]
    written_by: str
    written_at: datetime
    thread_id: str
    agent_version: str


class MemoryStore(Protocol):
    """Raw rows in and out; validation is shared (`parse_rows`): a bad row is skipped the same way in every adapter."""

    async def put(self, row: Row) -> None: ...
    async def rows(
        self, org_id: UUID, entity: str | None = None, namespace: str | None = None, prefix: str = ""
    ) -> list[dict[str, Any]]: ...
    async def delete(self, org_id: UUID, entity: str, namespace: str, key: str) -> int: ...
    async def erase(self, org_id: UUID, entity: str | None = None) -> int: ...


class InMemoryMemory:
    def __init__(self) -> None:
        self._rows: dict[tuple[UUID, str, str, str], dict[str, Any]] = {}

    async def put(self, row: Row) -> None:
        self._rows[(row.org_id, row.entity, row.namespace, row.key)] = row.model_dump()

    async def rows(
        self, org_id: UUID, entity: str | None = None, namespace: str | None = None, prefix: str = ""
    ) -> list[dict[str, Any]]:
        return [
            dict(r)
            for (o, e, n, k), r in self._rows.items()
            if o == org_id and entity in (None, e) and namespace in (None, n) and k.startswith(prefix)
        ]

    async def delete(self, org_id: UUID, entity: str, namespace: str, key: str) -> int:
        return int(self._rows.pop((org_id, entity, namespace, key), None) is not None)

    async def erase(self, org_id: UUID, entity: str | None = None) -> int:
        doomed = [k for k in self._rows if k[0] == org_id and entity in (None, k[1])]
        for k in doomed:
            del self._rows[k]
        return len(doomed)


# Every statement carries the organization predicate; tests/test_close_memory_store.py pins that, as
# test_architecture.py pins the ACL predicate on chunk queries.
_PUT_SQL = (
    "INSERT INTO close_memory "
    "(org_id, entity, namespace, key, value, written_by, written_at, thread_id, agent_version) "
    "VALUES (%(org_id)s, %(entity)s, %(namespace)s, %(key)s, %(value)s, %(written_by)s, %(written_at)s, "
    "%(thread_id)s, %(agent_version)s) "
    "ON CONFLICT (org_id, entity, namespace, key) DO UPDATE SET value = EXCLUDED.value, "
    "written_by = EXCLUDED.written_by, written_at = EXCLUDED.written_at, thread_id = EXCLUDED.thread_id, "
    "agent_version = EXCLUDED.agent_version"
)
_ROWS_SQL = (
    "SELECT org_id, entity, namespace, key, value, written_by, written_at, thread_id, agent_version FROM close_memory "
    "WHERE org_id = %(org_id)s AND (%(entity)s::text IS NULL OR entity = %(entity)s) "
    "AND (%(namespace)s::text IS NULL OR namespace = %(namespace)s) AND starts_with(key, %(prefix)s) "
    "ORDER BY written_at DESC, key"
)
_DELETE_SQL = (
    "DELETE FROM close_memory WHERE org_id = %(org_id)s AND entity = %(entity)s AND namespace = %(namespace)s "
    "AND key = %(key)s"
)
_ERASE_SQL = "DELETE FROM close_memory WHERE org_id = %(org_id)s AND (%(entity)s::text IS NULL OR entity = %(entity)s)"


class PostgresMemory:
    async def put(self, row: Row) -> None:
        from psycopg.types.json import Jsonb

        from ... import db  # local import: the offline close never loads the database driver

        await db.execute(_PUT_SQL, {**row.model_dump(), "org_id": str(row.org_id), "value": Jsonb(row.value)})

    async def rows(
        self, org_id: UUID, entity: str | None = None, namespace: str | None = None, prefix: str = ""
    ) -> list[dict[str, Any]]:
        from ... import db

        params = {"org_id": str(org_id), "entity": entity, "namespace": namespace, "prefix": prefix}
        return await db.fetch(_ROWS_SQL, params)

    async def delete(self, org_id: UUID, entity: str, namespace: str, key: str) -> int:
        from ... import db

        return await db.execute(
            _DELETE_SQL, {"org_id": str(org_id), "entity": entity, "namespace": namespace, "key": key}
        )

    async def erase(self, org_id: UUID, entity: str | None = None) -> int:
        from ... import db

        return await db.execute(_ERASE_SQL, {"org_id": str(org_id), "entity": entity})


_store: MemoryStore | None = None


def configure(store: MemoryStore | None = None) -> None:
    """Tests inject a store; None resets to the default, chosen on first use."""
    global _store
    _store = store


def current() -> MemoryStore:
    global _store
    if _store is None:
        _store = PostgresMemory() if settings.hr_close_memory == "postgres" else InMemoryMemory()
    return _store


def parse_rows(raw: list[dict[str, Any]]) -> list[Row]:
    """Valid rows, newest first. An unreadable row is skipped with a warning: memory never breaks a close."""
    out: list[Row] = []
    for r in raw:
        try:
            out.append(Row.model_validate(r))
        except ValidationError as exc:
            log.warning("close memory row skipped, unreadable: %s", exc.errors()[0]["type"])
    return sorted(out, key=lambda r: r.written_at, reverse=True)
