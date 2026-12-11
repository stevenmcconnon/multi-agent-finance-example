"""The run log: one record per finished close, so a later release can be replayed against what really happened.
ADR 0016 is the decision record; `evals/close/replay.py` reads these records.

A record holds what is needed to re-run the close and to compare the result, and nothing a person typed that the
guardrail redactor has not seen: the organization's id (never its name), the entity and period, the agent version and
cohort, a REFERENCE to the books plus their content hash (never the books, never a memo), the package outcome as ids,
accounts and cents, the controller's decision with its notes redacted, and the time the controller took.

Writing the log never fails a close: a sink that raises is logged as a warning and the close goes on.

In production: the sink is an append-only stream (Amazon Kinesis Data Firehose to Amazon Simple Storage Service (S3)
    with object lock), the books reference is the immutable snapshot's object version, and the log is readable only by
    the evaluation role. In this demo: the sink is a local JavaScript Object Notation (JSON) Lines file named by
    HR_CLOSE_RUN_LOG (unset means no log) and the books reference is the scenario's mutation recipe (the books are
    synthetic), because there is no stream or snapshot store here."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from ..guardrails.input import redact
from .books import Books

log = logging.getLogger(__name__)
SCHEMA = 1


class RunSink(Protocol):
    def write(self, record: dict[str, Any]) -> None: ...


class FileSink:
    def __init__(self, path: Path) -> None:
        self.path = path

    def write(self, record: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as f:
            f.write(json.dumps(record, sort_keys=True) + "\n")


class ListSink:
    """Keeps records in memory: the replay's sink (it must never write the real log) and the tests'."""

    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def write(self, record: dict[str, Any]) -> None:
        self.records.append(record)


_sink: RunSink | None = None


def configure(sink: RunSink | None = None) -> None:
    global _sink
    _sink = sink


def _current() -> RunSink | None:
    if _sink:
        return _sink
    path = os.environ.get("HR_CLOSE_RUN_LOG")
    return FileSink(Path(path)) if path else None


def short_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def books_hash(books: Books) -> str:
    return hashlib.sha256(books.model_dump_json().encode()).hexdigest()[:16]


def outcome(report: dict[str, Any]) -> dict[str, Any]:
    """What the close produced, as ids, accounts and cents: the part that must not change between versions."""
    return {
        "status": report["status"],
        "entries": sorted(
            (
                {
                    "id": e["id"],
                    "source": e["source"],
                    "status": e["status"],
                    "lines": sorted([x["account"], x["debit_cents"], x["credit_cents"]] for x in e["lines"]),
                }
                for e in report["entries"]
            ),
            key=lambda e: e["id"],
        ),
        "findings": sorted(
            ({k: f[k] for k in ("id", "kind", "treatment", "level", "amount_cents")} for f in report["findings"]),
            key=lambda f: f["id"],
        ),
    }


def build(state: dict[str, Any], report: dict[str, Any], now: float, books: Books | None) -> dict[str, Any]:
    findings = report["findings"]
    scored = sorted((f for f in findings if "attention" in f), key=lambda f: (-f["attention"]["score"], f["id"]))
    decision = state.get("decision")
    return {
        "record": "close_run",
        "schema": SCHEMA,
        "run": short_hash(state["thread_id"]),
        "organization": state["principal"]["org_id"],  # an id, never a name; a replay needs it (entry ids hash it)
        "entity": state["entity"],
        "period": state["period"],
        "agent_version": report["agent_version"],
        "release": state.get("release"),
        "input": {
            "books_ref": state.get("books_ref"),
            "books_sha256": books_hash(books) if books else None,
        },
        "outcome": outcome(report),
        "explanations": [
            {"account": c["account"], "grounded": c["grounded"], "citations": sorted(x["uri"] for x in c["citations"])}
            for c in sorted(report["commentary"], key=lambda c: c["account"])
        ],
        "flagged": sorted(f["id"] for f in findings if f.get("flags")),
        "attention_ranked": [f["id"] for f in scored],
        "decision": None
        if decision is None
        else {
            "approved": sorted(decision.get("approved", [])),
            "rejected": {k: redact(v)[0] for k, v in sorted(decision.get("rejected", {}).items())},
        },
        "timings": {"decision_seconds": now - state["prepared_at"] if decision and "prepared_at" in state else None},
        "recorded_at": datetime.fromtimestamp(now, UTC).isoformat(),
    }


def append(state: dict[str, Any], report: dict[str, Any], now: float, books: Books | None = None) -> None:
    """shortcut: at-least-once (a replayed `report` node writes twice); readers dedupe on `run`. Upgrade with a
    conditional write keyed on `run` when the sink is a table."""
    try:
        if sink := _current():
            sink.write(build(state, report, now, books))
    except Exception as e:  # the log is a witness, not a gate: no failure here may change the close
        log.warning("close run log write failed (%s); the close is unaffected", type(e).__name__)
