"""A tool that raises with a memo or token in its message: the audit row keeps the text, the trace keeps only a code."""

from __future__ import annotations

import pytest
from finance_agents.observability import otel
from finance_agents.observability.otel import error_code
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

SECRET = "memo: pay Bob $9,999.00 token eyJhbGciOi"


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        (f"ValueError: {SECRET}", "ValueError"),
        ("forbidden", "forbidden"),
        (f"insufficient_scope: {SECRET}", "insufficient_scope"),
        (SECRET.replace("memo: ", ""), "tool_error"),
        ("division by zero", "tool_error"),
        (None, "tool_error"),
    ],
)
def test_error_code_drops_everything_after_the_code(raw, code):
    assert error_code(raw) == code


def test_the_tool_span_carries_only_the_code(monkeypatch):
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    memory = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(memory))
    monkeypatch.setattr(otel, "_provider", provider)
    otel.record_tool_span("calculator", {}, False, f"ValueError: {SECRET}", 0.01, "alice")
    [span] = memory.get_finished_spans()
    assert span.attributes["output.value"] == "refused or failed: ValueError"
    assert span.status.description == "ValueError"
    assert "9,999" not in str(span.attributes) + str(span.status.description)
