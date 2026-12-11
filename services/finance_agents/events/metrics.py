"""Prometheus series for the event intake, on the default registry that `/metrics` serves.

Labels are two small fixed sets (OUTCOMES, REASONS); `observe` refuses anything else, so a free-text error can never
become a new time series. Never an entity, organization, user or event id.

In production: scraped like observability/metrics.py; queue depth and oldest-message age come from the queue's own
    CloudWatch metrics (ApproximateNumberOfMessagesVisible, ApproximateAgeOfOldestMessage), which the Terraform alarms
    watch, so these two gauges would not be set.
In this demo: the worker sets the gauges from MemoryQueue, because the in-memory queue publishes nothing itself.
"""

from __future__ import annotations

from prometheus_client import Counter, Gauge

OUTCOMES = frozenset({"started", "duplicate", "refused", "retried", "dead_lettered"})
REASONS = frozenset(
    {
        "none",
        "invalid_envelope",
        "unknown_schema_version",
        "unknown_principal",
        "not_permitted",
        "period_closed",
        "transient",
        "internal",
    }
)

RECEIVED = Counter("close_events_received_total", "Deliveries of a close event, duplicates and retries included")
HANDLED = Counter("close_events_total", "What a delivery came to", ["outcome", "reason"])
QUEUE_DEPTH = Gauge("close_events_queue_depth", "Messages waiting or in flight (memory queue)", ["queue"])
OLDEST_AGE = Gauge("close_events_oldest_message_age_seconds", "Age of the oldest message (memory queue)", ["queue"])


def observe(outcome: str, reason: str) -> None:
    if outcome not in OUTCOMES or reason not in REASONS:
        raise ValueError(f"unbounded label: {outcome!r}/{reason!r}")
    HANDLED.labels(outcome, reason).inc()
