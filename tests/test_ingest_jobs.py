"""Ingest job boundary: idempotency key, the dead letter after five failures, the audit kind and embedding retries."""

from __future__ import annotations

import pytest
from finance_agents.ingest import jobs
from ingest_helpers import MSG


def test_idempotency_key_is_stable_and_version_sensitive():
    k = jobs.idempotency_key(MSG["org_id"], "edgar", MSG["source_id"], MSG["version"])
    assert k == jobs.idempotency_key(MSG["org_id"], "edgar", MSG["source_id"], MSG["version"]) and len(k) == 64
    assert k != jobs.idempotency_key(MSG["org_id"], "edgar", MSG["source_id"], "0000320193-24-000124")


class _FakeJobsTable:
    """Just enough of ingest_jobs for jobs.py's three statements."""

    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    async def fetch(self, sql: str, params):
        if sql.startswith("INSERT INTO ingest_jobs"):
            row = self.rows.setdefault(params[4], {"id": params[4], "status": "queued", "attempts": 0})
            return [dict(row)]
        if "SET status = 'dead'" in sql:
            self.rows[params[0]]["status"] = "dead"
            return [{"id": params[0]}]
        status, error, inc, job_id = params
        row = self.rows[job_id]
        row.update(status=status, error=error, attempts=row["attempts"] + inc)
        return [{"attempts": row["attempts"]}]


async def test_jobs_go_dead_on_fifth_failure_and_then_skip():
    table, calls = _FakeJobsTable(), []

    async def boom(msg):
        calls.append(1)
        raise RuntimeError("edgar 503")

    for _ in range(jobs.MAX_ATTEMPTS - 1):
        with pytest.raises(RuntimeError):
            await jobs.run(MSG, boom, fetch=table.fetch)
        assert table.rows[next(iter(table.rows))]["status"] == "failed"
    with pytest.raises(jobs.JobDead):
        await jobs.run(MSG, boom, fetch=table.fetch)
    (row,) = table.rows.values()
    assert row["status"] == "dead" and row["attempts"] == 5 and row["error"] == "edgar 503"
    assert await jobs.run(MSG, boom, fetch=table.fetch) == "skipped" and len(calls) == 5


async def test_jobs_succeed_then_skip():
    table = _FakeJobsTable()

    async def ok(msg):
        return None

    assert await jobs.run(MSG, ok, fetch=table.fetch) == "succeeded"
    assert await jobs.run(MSG, ok, fetch=table.fetch) == "skipped"


async def test_writer_ingest_audit_kind_is_accepted(monkeypatch):
    from finance_agents.authz import audit
    from finance_agents.ingest import writer

    seen = []

    async def sink(kind, principal, payload, thread_id):
        seen.append((kind, principal, payload))

    monkeypatch.setattr(audit, "AUDIT_SINK", sink)
    await audit.record("ingest", None, {"document_id": "x"})
    assert seen == [("ingest", None, {"document_id": "x"})]
    assert writer.content_hash(b"abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


async def test_bedrock_embedder_retries_throttling_then_succeeds():
    import io
    import json

    from botocore.exceptions import ClientError
    from finance_agents.retrieval.embed import BedrockEmbedder

    calls = []

    class Client:
        def invoke_model(self, **_):
            calls.append(1)
            if len(calls) < 3:
                raise ClientError({"Error": {"Code": "ThrottlingException"}}, "InvokeModel")
            return {"body": io.BytesIO(json.dumps({"embedding": [0.0] * 512}).encode())}

    vecs = await BedrockEmbedder(client=Client()).embed(["a"])
    assert len(vecs) == 1 and len(calls) == 3
