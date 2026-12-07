"""Operational counters for the audit framework, emitted through standard logging.

Marketplace has no metrics platform, so each count is a structured log line
(`event=audit_metric name=... count=...`) that existing log-based alerting can match.
Labels are fixed vocabulary only: never user content, identifiers or exception text.
"""

import logging
from collections import Counter
from threading import Lock
from typing import Literal

logger = logging.getLogger("marketplace.audit")

AuditMetric = Literal[
    "events_written",
    "writer_failures",
    "missing_context",
    "unsupported_dml",
    "security_events_recorded",
    "security_event_failures",
    "security_events_throttled",
    "serialization_failures",
    "payload_size_violations",
    "archive_failures",
]

_counts: Counter[str] = Counter()
_lock = Lock()
# Failures are logged on every occurrence; routine volume is only counted.
_ALERTING: frozenset[str] = frozenset(
    {
        "writer_failures",
        "missing_context",
        "unsupported_dml",
        "security_event_failures",
        "serialization_failures",
        "payload_size_violations",
        "archive_failures",
    }
)


def record_metric(
    name: AuditMetric, amount: int = 1, *, reason: str | None = None
) -> None:
    """Count one audit occurrence; failures also leave a warning-level log line."""
    with _lock:
        _counts[name] += amount
    if name in _ALERTING:
        # The reason is a fixed code chosen by audit code, never caller-supplied text.
        logger.warning(
            "event=audit_metric name=%s count=%d reason=%s", name, amount, reason or "-"
        )


def snapshot() -> dict[str, int]:
    """Current in-process totals, for tests and diagnostics endpoints."""
    with _lock:
        return dict(_counts)


def reset() -> None:
    with _lock:
        _counts.clear()
