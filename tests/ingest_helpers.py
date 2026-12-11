"""Shared offline wiring for the ingest_* tests: the one filing message every job and discovery test starts from."""

from __future__ import annotations

MSG = {
    "org_id": "00000000-0000-0000-0000-000000000001",
    "source": "edgar",
    "source_id": "0000320193-24-000123",
    "version": "0000320193-24-000123",
    "form": "10-K",
    "ticker": "AAPL",
}
