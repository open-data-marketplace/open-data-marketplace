"""Typed audit event contract accepted by the central audit writer."""

import re
from dataclasses import dataclass, field

from app.audit.changes import FieldChange
from app.audit.vocabulary import (
    AUDIT_EVENT_CATEGORIES,
    AUDIT_OPERATIONS,
    AUDIT_OUTCOMES,
    AUDIT_SOURCES,
    AUDIT_SUBJECT_RELATIONSHIPS,
    AUDIT_SUBJECT_TYPES,
    AuditEventCategory,
    AuditOperation,
    AuditOutcome,
    AuditSource,
    AuditSubjectRelationship,
    AuditSubjectType,
)

MAX_DESCRIPTION_CHARS = 2000
SECURITY_OPERATIONS = ("authenticate", "authorize")
# Correlation-style identifiers are opaque labels, never free text.
_IDENTIFIER = re.compile(r"^[A-Za-z0-9._:\-]{1,64}$")
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")


class AuditEventError(ValueError):
    """The event violates the audit contract; nothing has been written."""


def _check_member(label: str, value: str, allowed: tuple[str, ...]) -> None:
    # Untrusted callers must never introduce new event names or subjects.
    if value not in allowed:
        raise AuditEventError(f"Unsupported audit {label}: {value!r}")


def _check_identifier(label: str, value: str | None) -> None:
    if value is not None and not _IDENTIFIER.match(value):
        raise AuditEventError(f"Invalid audit {label}")


@dataclass(frozen=True)
class AuditSubject:
    """One logical subject an event concerns, by stable string identifier."""

    type: AuditSubjectType
    id: str
    relationship: AuditSubjectRelationship = "related"

    def __post_init__(self) -> None:
        _check_member("subject type", self.type, AUDIT_SUBJECT_TYPES)
        _check_member(
            "subject relationship", self.relationship, AUDIT_SUBJECT_RELATIONSHIPS
        )
        # Subject IDs are stable strings so deleted or composite keys remain referable.
        if (
            not isinstance(self.id, str)
            or not 1 <= len(self.id) <= 255
            or self.id != self.id.strip()
            or _CONTROL_CHARACTERS.search(self.id)
        ):
            raise AuditEventError(
                "Audit subject IDs must be 1-255 printable characters"
            )


@dataclass(frozen=True)
class AuditEvent:
    """A validated description of one audited business change or governance action."""

    category: AuditEventCategory
    operation: AuditOperation
    subjects: tuple[AuditSubject, ...]
    description: str
    outcome: AuditOutcome = "success"
    # Physical record the change touched; defaults to the primary subject.
    object_type: str | None = None
    object_id: str | None = None
    # Retention policy is looked up by this physical model name.
    change_model: str | None = None
    field_changes: dict[str, FieldChange] = field(default_factory=dict)
    metadata: dict[str, object] | None = None
    source: AuditSource | None = None
    request_id: str | None = None
    correlation_id: str | None = None
    operation_id: str | None = None
    transaction_id: str | None = None
    on_behalf_of_user_id: int | None = None
    credential_id: str | None = None
    data_domain_id: int | None = None
    application_domain_id: int | None = None

    def __post_init__(self) -> None:
        _check_member("category", self.category, AUDIT_EVENT_CATEGORIES)
        _check_member("operation", self.operation, AUDIT_OPERATIONS)
        _check_member("outcome", self.outcome, AUDIT_OUTCOMES)
        if self.source is not None:
            _check_member("source", self.source, AUDIT_SOURCES)
        # A mutation receipt exists only because the business change succeeded.
        if self.category == "mutation" and self.outcome != "success":
            raise AuditEventError("Mutation events must have a success outcome")
        if not 1 <= len(self.description) <= MAX_DESCRIPTION_CHARS:
            raise AuditEventError("Audit description is empty or too long")
        is_security = self.category == "security"
        # Security events record refused attempts, so they never claim a success.
        if is_security and (
            self.outcome == "success" or self.operation not in SECURITY_OPERATIONS
        ):
            raise AuditEventError(
                "Security events record a refused authenticate/authorize"
            )
        if not is_security and self.operation in SECURITY_OPERATIONS:
            raise AuditEventError("Only security events use authenticate/authorize")
        primaries = [s for s in self.subjects if s.relationship == "primary"]
        # A refused attempt may have no identifiable subject; other events always do.
        if len(primaries) != 1 and not (is_security and not self.subjects):
            raise AuditEventError("An audit event needs exactly one primary subject")
        pairs = [(s.type, s.id) for s in self.subjects]
        if len(set(pairs)) != len(pairs):
            raise AuditEventError("An audit event cannot repeat a subject")
        if self.field_changes and not self.change_model:
            raise AuditEventError("Field changes require the model they belong to")
        for label, value in (
            ("request ID", self.request_id),
            ("correlation ID", self.correlation_id),
            ("operation ID", self.operation_id),
            ("transaction ID", self.transaction_id),
            ("credential ID", self.credential_id),
        ):
            _check_identifier(label, value)
        for label, number in (
            ("on-behalf-of user", self.on_behalf_of_user_id),
            ("Data Domain", self.data_domain_id),
            ("Application Domain", self.application_domain_id),
        ):
            if number is not None and (
                not isinstance(number, int) or isinstance(number, bool) or number < 1
            ):
                raise AuditEventError(f"Invalid {label} ID")
        if self.object_type is not None and not 1 <= len(self.object_type) <= 100:
            raise AuditEventError("Invalid audit object type")
        if self.object_id is not None and not 1 <= len(self.object_id) <= 255:
            raise AuditEventError("Invalid audit object ID")

    @property
    def primary(self) -> AuditSubject:
        # Validation guarantees exactly one primary subject.
        return next(s for s in self.subjects if s.relationship == "primary")

    @property
    def primary_or_none(self) -> AuditSubject | None:
        # Security events without a known subject have no primary.
        return next((s for s in self.subjects if s.relationship == "primary"), None)
