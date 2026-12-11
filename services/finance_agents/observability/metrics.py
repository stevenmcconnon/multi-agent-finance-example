"""Prometheus counters for the month-end close, on the default registry that `/metrics` serves.

Every label is a small fixed set: a status, a finding kind and treatment, a guardrail kind. Never an entity, an
organization or a thread id: each new value would be a new time series held for the life of the process and the
scraper, and a business name has no place in a metrics store.

In production: the same series scraped by Amazon Managed Service for Prometheus, with alert rules next to the service.
In this demo: the process-local default registry, read by `/metrics` or a test, because no Prometheus runs here.
"""

from __future__ import annotations

from typing import Any

from prometheus_client import Counter, Histogram

RUNS = Counter("close_runs_total", "Closes that reached a final status", ["status"])
FINDINGS = Counter("close_findings_total", "Findings of finished closes", ["kind", "treatment"])
WITHHELD = Counter("close_explanations_withheld_total", "Variance explanations withheld for a person to write")
GUARDRAIL_HITS = Counter(
    "close_guardrail_hits_total", "Books text redacted or withheld at the input guardrail", ["kind"]
)
ESCALATIONS = Counter("close_escalations_total", "Approvals nobody answered in time", ["final"])
APPROVAL_WAIT = Histogram(
    "close_approval_wait_seconds",
    "From the package being ready to an approver's decision",
    buckets=(60, 600, 3600, 4 * 3600, 24 * 3600, 3 * 24 * 3600, 7 * 24 * 3600),
)


def record_finished(report: dict[str, Any], withheld: int) -> None:
    """One finished close: its status, its findings, and the explanations a person must now write."""
    RUNS.labels(report["status"]).inc()
    for f in report["findings"]:
        FINDINGS.labels(f["kind"], f["treatment"]).inc()
    WITHHELD.inc(withheld)


# Model usage (observability/usage.py). Organization is deliberately NOT a label here: one series per customer would
# grow without bound. The organization is on each audit row (kind model.call), where a per-organization sum belongs.
MODEL_TOKENS = Counter(
    "model_tokens_total", "Model tokens, input and output", ["use_case", "task", "model", "direction"]
)
MODEL_CALLS = Counter("model_calls_total", "Model calls by outcome", ["use_case", "task", "model", "outcome"])
