"""The close through the real API module exports no memo, amount, identity or package text, whoever set tracing up
first. The API's own `setup_otel` path runs; only the network exporters are swapped for memory."""

from __future__ import annotations

import json

import pytest
from finance_agents.api import app as api
from finance_agents.observability import otel
from openinference.instrumentation.langchain import LangChainInstrumentor
from opentelemetry import trace
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from test_api_close import BODY, _auth, client  # noqa: F401  (the fixture)


@pytest.fixture
def exported(monkeypatch):
    import opentelemetry.sdk.trace.export as export

    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    memory = InMemorySpanExporter()
    monkeypatch.setattr(export, "BatchSpanProcessor", lambda _exporter: SimpleSpanProcessor(memory))
    monkeypatch.setattr(otel, "_tracing_done", False)
    monkeypatch.setattr(otel, "_done", False)
    monkeypatch.setattr(otel, "_provider", None)
    monkeypatch.setattr(trace, "_TRACER_PROVIDER_SET_ONCE", trace._TRACER_PROVIDER_SET_ONCE.__class__())
    monkeypatch.setattr(trace, "_TRACER_PROVIDER", None)
    LangChainInstrumentor().uninstrument()
    otel.setup_otel(api.app)  # exactly what api/app.py calls at import
    yield memory
    LangChainInstrumentor().uninstrument()


def test_a_close_through_the_api_exports_no_package_text(client, exported):  # noqa: F811
    started = client.post("/close", json=BODY, headers=_auth("alice")).json()
    entries = started["package"]["entries"]
    client.post(
        f"/close/{started['thread_id']}/decide",
        json={"approved": [e["id"] for e in entries], "rejected": []},
        headers=_auth("carol"),
    )
    spans = exported.get_finished_spans()
    assert any(s.name == "close.prepare" for s in spans)  # the API's provider really exported
    everything = json.dumps(
        [
            [{k: str(v) for k, v in s.attributes.items()}, str(s.status.description)]
            + [{k: str(v) for k, v in e.attributes.items()} for e in s.events]
            for s in spans
        ]
    )
    for e in entries:
        assert e["memo"] not in everything
    assert "amount_cents" not in everything and "package" not in everything
    interrupts = [e for s in spans for e in s.events if e.name == "exception"]
    assert interrupts and all(set(e.attributes) == {"exception.type"} for e in interrupts)
