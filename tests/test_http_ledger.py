"""HttpLedger's wire behaviour against a fake service (httpx.MockTransport): which failures the tool runner retries,
and that ids cannot rewrite the request path. The contract against the real Go service is test_ledger_contract.py."""

from __future__ import annotations

from uuid import UUID

import httpx
import pytest
from finance_agents.close.ledger import HttpLedger, LedgerError
from finance_agents.contracts import Principal
from finance_agents.harness.runner import RETRY_ON, TransientError
from opentelemetry.sdk.trace import TracerProvider

CAROL = Principal(user_id="carol", org_id=UUID(int=1), org_slug="acme", groups=[], roles=["admin"])


def ledger(handler) -> HttpLedger:
    client = httpx.AsyncClient(base_url="http://ledger", transport=httpx.MockTransport(handler))
    return HttpLedger("http://ledger", client=client)


def refuse(request: httpx.Request) -> httpx.Response:
    return httpx.Response(404, json={"error": "not_found"})


async def test_a_server_fault_is_retryable_by_the_runner():
    with pytest.raises(RETRY_ON) as caught:
        await ledger(lambda r: httpx.Response(503, text="upstream down")).post(CAROL, "t", "e1")
    assert isinstance(caught.value, TransientError)


async def test_a_dropped_connection_is_retryable_by_the_runner():
    def drop(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(TransientError):
        await ledger(drop).entries(CAROL, "t", "acme-us", "2026-11")


async def test_a_refusal_is_a_ledger_error_and_not_retried():
    with pytest.raises(LedgerError) as caught:
        await ledger(refuse).post(CAROL, "t", "e1")
    assert caught.value.code == "not_found"


@pytest.mark.parametrize("hostile", ["a/b", "x/../../periods/acme-us/2026-11/close", "a?b=1", "a#b"])
async def test_ids_cannot_rewrite_the_request_path(hostile):
    seen: list[bytes] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.raw_path)
        return refuse(request)

    svc = ledger(record)
    for call in (svc.post(CAROL, "t", hostile), svc.close_period(CAROL, "t", hostile, hostile)):
        with pytest.raises(LedgerError):
            await call
    assert len(seen) == 2
    assert seen[0].startswith(b"/v1/entries/") and seen[0].endswith(b"/post") and seen[0].count(b"/") == 4
    assert seen[1].startswith(b"/v1/periods/") and seen[1].endswith(b"/close") and seen[1].count(b"/") == 5


async def test_every_call_carries_the_active_trace_as_a_traceparent(monkeypatch):
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")  # conftest turns the SDK off; this provider is the test's own
    seen: list[str | None] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("traceparent"))
        return httpx.Response(200, json={"entries": []})

    with TracerProvider().get_tracer("test").start_as_current_span("close.prepare") as span:
        await ledger(record).entries(CAROL, "t", "acme-us", "2026-11")
    context = span.get_span_context()
    assert [h[:-3] for h in seen] == [f"00-{context.trace_id:032x}-{context.span_id:016x}"]  # then the flags
    await ledger(record).entries(CAROL, "t", "acme-us", "2026-11")  # no active span: no header, never a bogus one
    assert seen[1] is None
