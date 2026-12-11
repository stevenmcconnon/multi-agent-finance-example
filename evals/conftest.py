"""Fixtures shared by both eval suites (close and rag)."""

from __future__ import annotations

from typing import Any

import pytest
from finance_agents.authz import audit


@pytest.fixture
def audit_sink(monkeypatch) -> list[dict[str, Any]]:
    """Every audit row of the test as {kind, user, payload, thread_id}; nothing reaches Postgres."""
    rows: list[dict[str, Any]] = []

    async def sink(kind, principal, payload, thread_id):
        rows.append(
            {"kind": kind, "user": principal.user_id if principal else None, "payload": payload, "thread_id": thread_id}
        )

    monkeypatch.setattr(audit, "AUDIT_SINK", sink)
    return rows
