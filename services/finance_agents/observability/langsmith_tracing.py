"""LangSmith as a second, opt-in trace sink next to OpenTelemetry (otel.py). LangChain and LangGraph emit to LangSmith
by themselves when its environment variables are set, so this file only decides whether they are, and names the run.

Off unless `LANGSMITH_TRACING=true` AND `LANGSMITH_API_KEY` is set: a key alone, or the flag alone, sends nothing.
`private=True` (the close) also sets LangSmith's own hide switches, because a close run holds memos and amounts, the
same reason `otel.privacy_processor` strips exception text.

In production: LangSmith is a workspace-level service with its own retention and access control; keys come from a
  secrets manager and the hide switches are set per project.
In this demo: three settings in `.env`, off by default and never run in this repository, because it sends traces to
  an external service and needs the owner's key.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from ..config import settings

log = logging.getLogger(__name__)


def setup_langsmith(*, private: bool = False) -> bool:
    """Export the LangSmith variables once at startup, before the first run (the SDK caches what it reads). Returns
    whether tracing is on. Never fails startup."""
    if not settings.langsmith_tracing:
        return False
    if not settings.langsmith_api_key:
        log.warning("LANGSMITH_TRACING is true but LANGSMITH_API_KEY is empty; LangSmith tracing stays off")
        return False
    env = {
        "LANGSMITH_TRACING": "true",
        "LANGSMITH_API_KEY": settings.langsmith_api_key,
        "LANGSMITH_PROJECT": settings.langsmith_project,
    }
    if private:  # inputs and outputs are each node's whole state; run metadata (ids, version) stays readable
        env |= {"LANGSMITH_HIDE_INPUTS": "true", "LANGSMITH_HIDE_OUTPUTS": "true"}
    os.environ.update(env)
    return True


def langsmith_config(use_case: str, thread_id: str, otel_trace_id: str | None = None) -> dict[str, Any]:
    """Tags and metadata to merge into a graph run's config, so a LangSmith run is found by the same thread id and
    OpenTelemetry trace id the close report carries. No organization or user: those stay in the audit table."""
    metadata = {"use_case": use_case, "thread_id": thread_id}
    if use_case == "close":
        from .. import close  # read late: the version constant is owned by the close package

        if version := getattr(close, "CLOSE_AGENT_VERSION", None):
            metadata["agent_version"] = version
    if otel_trace_id:
        metadata["otel_trace_id"] = otel_trace_id
    return {"tags": [f"use_case:{use_case}"], "metadata": metadata}
