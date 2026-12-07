"""Independent persistence of refused authentication and authorization attempts.

A refused request rolls its business transaction back, so evidence of the refusal is
written in its own short transaction on a separate session. Recording is best effort
by design: a failure is logged without sensitive content and never changes the HTTP
outcome. There is no queue; each call is a bounded synchronous insert.
"""

import logging
import time
from collections import OrderedDict, deque
from threading import Lock
from typing import Literal

from app.audit.context import AuditContext
from app.audit.events import AuditEvent, AuditSubject
from app.audit.metrics import record_metric
from app.audit.request_scope import current_scope
from app.audit.vocabulary import AuditSource, AuditSubjectType
from app.audit.writer import write_audit_event

logger = logging.getLogger("marketplace.audit")

SecurityReason = Literal[
    "invalid_credentials",
    "not_authenticated",
    "credential_invalid",
    "credential_expired",
    "credential_revoked",
    "forbidden",
    "audit_record_protected",
]
SECURITY_REASONS: tuple[str, ...] = (
    "invalid_credentials",
    "not_authenticated",
    "credential_invalid",
    "credential_expired",
    "credential_revoked",
    "forbidden",
    "audit_record_protected",
)

# A sign-in flood must not flood the audit table: each distinct refusal is recorded
# at most this often within the window, and further repeats are only counted.
THROTTLE_LIMIT = 20
THROTTLE_WINDOW_SECONDS = 60.0
_MAX_TRACKED_KEYS = 1024
_recent: OrderedDict[tuple[str, str, str], deque[float]] = OrderedDict()
_throttle_lock = Lock()


def _allowed(reason: str, actor: str, source: str) -> bool:
    now = time.monotonic()
    key = (reason, actor, source)
    with _throttle_lock:
        window = _recent.get(key)
        if window is None:
            window = _recent[key] = deque()
            if len(_recent) > _MAX_TRACKED_KEYS:
                _recent.popitem(last=False)
        while window and now - window[0] > THROTTLE_WINDOW_SECONDS:
            window.popleft()
        if len(window) >= THROTTLE_LIMIT:
            return False
        window.append(now)
        return True


def reset_throttle() -> None:
    with _throttle_lock:
        _recent.clear()


def record_security_event(
    operation: Literal["authenticate", "authorize"],
    reason: SecurityReason,
    *,
    outcome: Literal["failure", "denied"] = "denied",
    source: AuditSource = "api",
    actor: AuditContext | None = None,
    subject: tuple[AuditSubjectType, str] | None = None,
    credential_id: str | None = None,
    metadata: dict[str, object] | None = None,
) -> bool:
    """Persist one refused attempt independently; returns whether it was stored.

    Only a verified `actor` is attributed; otherwise the caller is recorded as
    unauthenticated. Never pass passwords, tokens, headers or request bodies.
    """
    scope = current_scope()
    if scope is not None:
        scope.recorded = True
    context = actor or (scope.verified if scope else None)
    request_id = scope.request_id if scope else None
    if context is None:
        context = AuditContext.for_anonymous(source=source, request_id=request_id)
    elif request_id is not None:
        context = context.with_request(request_id)
    if reason not in SECURITY_REASONS:
        record_metric("security_event_failures", reason="unknown_reason")
        return False
    if not _allowed(reason, context.actor_id, source):
        record_metric("security_events_throttled", reason=reason)
        return False
    try:
        event = AuditEvent(
            category="security",
            operation=operation,
            outcome=outcome,
            subjects=(AuditSubject(subject[0], subject[1], "primary"),)
            if subject
            else (),
            description=f"{operation} {outcome}: {reason}",
            object_type="security_event",
            object_id=reason,
            metadata={"reason": reason, **(metadata or {})},
            source=source,
            credential_id=credential_id,
        )
        # A separate session and transaction: the refused request's rollback cannot undo this.
        # Imported lazily: the session module registers the audit listeners.
        from app.core.database.session import SessionLocal

        with SessionLocal() as db, db.begin():
            write_audit_event(db, event, actor=context)
    except Exception as error:
        # Only the exception class is logged; messages could echo submitted content.
        record_metric("security_event_failures", reason=type(error).__name__)
        logger.error(
            "event=audit_security_event_failed reason=%s error_type=%s",
            reason,
            type(error).__name__,
        )
        return False
    record_metric("security_events_recorded", reason=reason)
    return True
