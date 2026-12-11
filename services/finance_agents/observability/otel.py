"""Tracing for every entry point. `setup_tracing()` builds the one TracerProvider (OTel collector AND Phoenix) and the
LangGraph instrumentor; `setup_otel(app)` adds FastAPI instrumentation and Prometheus /metrics on top of it.
`record_tool_span` writes one TOOL span per guarded tool call. Startup never fails here: a collector that is down only
costs dropped spans (BatchSpanProcessor logs and moves on). OTEL_SDK_DISABLED=true makes the SDK hand out no-op tracers.

In production: the collector sidecar fans out to X-Ray/Tempo and Phoenix; sampling is set there.
In this demo: both endpoints are localhost from docker compose and every span is exported, because the
traffic is one developer.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import FastAPI

from ..config import settings

log = logging.getLogger(__name__)
_done = False
_tracing_done = False
_provider: Any = None  # the TracerProvider setup_tracing built; tests put their own here

# Close tool arguments that must never become span attributes: a memo is typed by outsiders and may hold a card
# number, and journal lines hold amounts. Entry ids, entities and periods stay.
NEVER_TRACED = frozenset({"memo", "lines", "source"})


_ERROR_CODE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def error_code(error: str | None) -> str:
    """The stable part of a tool error for a trace: a code (`forbidden`) or an exception type (`ValueError`), never
    the text after it, which can hold a memo, an amount or a token fragment. The full error stays in the audit row.
    shortcut: free text with no `code:` shape becomes `tool_error`; upgrade by giving every tool refusal a code."""
    head = (error or "").split(":", 1)[0].strip()
    return head if _ERROR_CODE.fullmatch(head) else "tool_error"


def get_tracer(name: str) -> Any:
    """The tracer of our own provider, else the global one (a no-op until some provider is set)."""
    from opentelemetry import trace

    return (_provider or trace).get_tracer(name)


def privacy_processor() -> Any:
    """For the close: keep only the exception TYPE on every span, and no status text. LangGraph's approval interrupt
    is recorded as an exception whose message is the whole package (memos, accounts, amounts), and a pydantic error
    repeats the input that failed. Add it BEFORE the exporting processors.
    shortcut: rewrites the SDK span's private `_events` and `_status` because the instrumentor has no hook for it;
    upgrade when openinference can redact exceptions itself."""
    from opentelemetry.sdk.trace import Event, SpanProcessor
    from opentelemetry.trace import Status

    class _KeepTypeOnly(SpanProcessor):
        def on_end(self, span: Any) -> None:
            span._events = [
                Event(e.name, {"exception.type": (e.attributes or {}).get("exception.type", "")}, e.timestamp)
                if e.name == "exception"
                else e
                for e in span.events
            ]
            span._status = Status(span.status.status_code)

    return _KeepTypeOnly()


def instrument_langgraph(provider: Any, *, private: bool = True) -> None:
    """One span per graph node and model call. Private by default: each node's input and output (the whole state)
    is hidden, because for the close it holds memos, amounts and the principal."""
    try:
        from openinference.instrumentation import TraceConfig
        from openinference.instrumentation.langchain import LangChainInstrumentor

        config = TraceConfig(hide_inputs=True, hide_outputs=True) if private else None
        LangChainInstrumentor().instrument(tracer_provider=provider, config=config)
    except Exception as exc:
        log.warning("LangGraph tracing not enabled: %s", exc)


def setup_tracing(*, private: bool = True) -> None:
    """Provider, exporters and LangGraph spans, once per process. Privacy is unconditional (exception text and
    status text dropped, graph inputs and outputs hidden), so no caller order can leave the close exposed; `private`
    is accepted for old callers and ignored.
    In production: a per-route policy could keep chat payloads for debugging.
    In this demo: every graph is private, because the first caller of a process-global provider used to decide."""
    global _tracing_done, _provider
    if _tracing_done:
        return
    _tracing_done = True
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import SERVICE_NAME, Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        # Phoenix files traces under this project name instead of "default".
        resource = Resource.create(
            {SERVICE_NAME: settings.otel_service_name, "openinference.project.name": "multi-agent-finance"}
        )
        provider = TracerProvider(resource=resource)
        provider.add_span_processor(privacy_processor())
        for endpoint in (settings.otel_exporter_otlp_endpoint, settings.phoenix_collector_endpoint):
            provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces", timeout=5))
            )
        trace.set_tracer_provider(provider)
        _provider = provider
        # No SQL spans: each statement in a streamed turn became its own top-level trace and buried the turns.
        instrument_langgraph(provider)
    except Exception as exc:
        log.warning("OpenTelemetry not enabled: %s", exc)


def setup_otel(app: FastAPI) -> None:
    global _done
    if _done:  # uvicorn --reload and tests may import the app twice
        return
    _done = True
    setup_tracing()
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        # The container health check calls /healthz every few seconds; traced, it buries the agent turns.
        FastAPIInstrumentor.instrument_app(app, tracer_provider=_provider, excluded_urls="healthz,metrics")
    except Exception as exc:
        log.warning("FastAPI tracing not enabled: %s", exc)
    expose_metrics(app)


def expose_metrics(app: FastAPI) -> None:
    """Prometheus /metrics: HTTP timings plus every counter in `observability/metrics.py`."""
    try:
        from prometheus_fastapi_instrumentator import Instrumentator

        Instrumentator(excluded_handlers=["/metrics", "/healthz"]).instrument(app).expose(
            app, endpoint="/metrics", include_in_schema=False
        )
    except Exception as exc:
        log.warning("Prometheus /metrics not enabled: %s", exc)


def record_tool_span(tool: str, arguments: dict, ok: bool, error: str | None, elapsed_s: float, user: str) -> None:
    """One TOOL span per guarded tool call, so a trace shows what the Researcher ran and how it ended.
    Emitted after the call with its real start time; never raises into the caller."""
    try:
        import json
        import time

        from opentelemetry.trace import Status, StatusCode

        end = time.time_ns()
        span = get_tracer("finance_agents.harness").start_span(
            f"tool {tool}",
            start_time=end - int(elapsed_s * 1e9),
            attributes={
                "openinference.span.kind": "TOOL",
                "tool.name": tool,
                "input.value": json.dumps({k: v for k, v in arguments.items() if k not in NEVER_TRACED}, default=str)[
                    :2000
                ],
                "output.value": "ok" if ok else f"refused or failed: {error_code(error)}",
                "user.id": user,
            },
        )
        span.set_status(Status(StatusCode.OK if ok else StatusCode.ERROR, None if ok else error_code(error)))
        span.end(end_time=end)
    except Exception as exc:  # tracing must never break a tool call
        log.debug("tool span not recorded: %s", exc)
