"""Turn detected row changes into structured audit events.

Values are read only from loaded column state or from narrowly scoped primary-key
lookups. Nothing here touches lazy relationships, so capturing a change never causes
hidden queries or depends on objects that no longer exist after a flush.
"""

import json
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from sqlalchemy import Connection, Table, select
from sqlalchemy.orm import InstanceState

from app.audit.changes import (
    MAX_CHANGES_BYTES,
    MISSING,
    NOT_CAPTURED,
    OMITTED,
    AuditPayloadError,
    AuditValue,
    FieldChange,
    build_changes,
)
from app.audit.context import AuditContext
from app.audit.coverage import AuditModelPolicy, Row, SubjectSpec, polymorphic_target
from app.audit.events import MAX_DESCRIPTION_CHARS, AuditEvent, AuditSubject
from app.audit.metrics import record_metric
from app.audit.policy import FieldPolicy, resolve_field_policy
from app.audit.vocabulary import AuditOperation

IGNORED_COLUMNS = frozenset({"created_at", "updated_at", "last_login_at"})
# Bulk system and import writes keep row-level evidence without field values.
_COMPACT_SOURCES = frozenset({"worker", "import", "system"})


class AuditCaptureError(RuntimeError):
    """A covered change cannot be described faithfully, so it must not be committed."""


class UnsupportedMutationError(AuditCaptureError):
    """A mutation shape on a covered table that no audit adapter can describe."""

    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        record_metric("unsupported_dml")


class _Unsupported:
    pass


UNSUPPORTED = _Unsupported()


def normalize(value: object) -> AuditValue | _Unsupported:
    """Convert a persisted Python value into a supported, stable audit value."""
    if value is None or isinstance(value, bool | int | str | Decimal | Enum):
        return value
    if isinstance(value, float):
        # repr() is the shortest exact round-trip form, so no digits are invented.
        return Decimal(repr(value))
    if isinstance(value, datetime):
        # Marketplace stores instants as naive UTC, so naive values are explicit UTC here.
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, date):
        return value
    if isinstance(value, dict | list):
        return json.loads(json.dumps(value, default=_json_fallback))
    return UNSUPPORTED


def _json_fallback(value: object) -> str:
    # Decimals and temporal values inside JSON columns are stored as exact text.
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime | Enum):
        return str(value.value if isinstance(value, Enum) else value.isoformat())
    if isinstance(value, date):
        return value.isoformat()
    raise AuditPayloadError(f"Unsupported JSON audit value: {type(value).__name__}")


def column_values(state: InstanceState[Any]) -> dict[str, object]:
    """Loaded column values by column name, never triggering a refresh query."""
    values: dict[str, object] = {}
    for attribute in state.mapper.column_attrs:
        name = attribute.columns[0].name
        if attribute.key in state.dict:
            values[name] = state.dict[attribute.key]
    return values


def changed_columns(state: InstanceState[Any]) -> list[str]:
    """Columns with pending changes; unloaded (expired) attributes cannot have any."""
    return [
        attribute.columns[0].name
        for attribute in state.mapper.column_attrs
        if attribute.columns[0].name not in IGNORED_COLUMNS
        and state.attrs[attribute.key].history.has_changes()
    ]


def load_preimages(
    connection: Connection, table: Table, identities: Sequence[tuple[object, ...]]
) -> dict[tuple[object, ...], Row]:
    """Read the stored rows an UPDATE or DELETE is about to change.

    The rows are locked because the statement is about to lock them anyway; reading
    them under the lock makes the "before" values those that were actually replaced,
    even when another transaction committed after this session loaded the object.
    """
    keys = list(table.primary_key.columns)
    found: dict[tuple[object, ...], Row] = {}
    if len(keys) == 1:
        for start in range(0, len(identities), 500):
            chunk = [identity[0] for identity in identities[start : start + 500]]
            result = connection.execute(
                select(table).where(keys[0].in_(chunk)).with_for_update()
            )
            for row in result.mappings():
                found[(row[keys[0].name],)] = dict(row)
        return found
    for identity in identities:
        row = (
            connection.execute(
                select(table)
                .where(
                    *(key == value for key, value in zip(keys, identity, strict=True))
                )
                .with_for_update()
            )
            .mappings()
            .first()
        )
        if row is not None:
            found[identity] = dict(row)
    return found


def _identifier(spec: SubjectSpec, row: Row, table: Table) -> str | None:
    column = spec.column or table.primary_key.columns.keys()[0]
    value = row.get(column)
    return None if value is None else f"{spec.prefix}{value}"


def resolve_subjects(
    policy: AuditModelPolicy, table: Table, row: Row, connection: Connection
) -> tuple[AuditSubject, ...]:
    """Name the primary subject and every other subject the same event concerns."""
    primary: tuple[str, str] | None = None
    if policy.subject is not None:
        identifier = _identifier(policy.subject, row, table)
        primary = None if identifier is None else (policy.subject.type, identifier)
    elif policy.resolver is not None:
        primary = policy.resolver(row, connection)
    if primary is None:
        raise AuditCaptureError(
            f"The audit subject of a '{policy.table}' change could not be resolved"
        )
    subjects = [AuditSubject(primary[0], primary[1], "primary")]  # type: ignore[arg-type]
    seen = {primary}
    candidates: list[tuple[str, str]] = []
    for spec in policy.related:
        identifier = _identifier(spec, row, table)
        if identifier is not None:
            candidates.append((spec.type, identifier))
    if policy.related_resolver is not None:
        # Contracts retain their Use Case audit subject through the selected Activity.
        related = policy.related_resolver(row, connection)
        if related is not None:
            candidates.append(related)
    if policy.target is not None:
        target = polymorphic_target(row, *policy.target)
        if target is not None:
            candidates.append(target)
    for subject_type, identifier in candidates:
        # One event is retrievable through each subject exactly once.
        if (subject_type, identifier) not in seen:
            seen.add((subject_type, identifier))
            subjects.append(AuditSubject(subject_type, identifier, "related"))  # type: ignore[arg-type]
    return tuple(subjects)


def attribution(policy: AuditModelPolicy, row: Row) -> tuple[int | None, int | None]:
    """Historical domain attribution copied from the row, when it names one."""

    def value(column: str | None) -> int | None:
        found = row.get(column) if column else None
        return found if isinstance(found, int) and found > 0 else None

    return value(policy.data_domain_column), value(policy.application_domain_column)


def _value_change(
    table: str,
    name: str,
    before: AuditValue | _Unsupported,
    after: AuditValue | _Unsupported,
) -> FieldChange:
    policy = resolve_field_policy(table, name)
    if before is UNSUPPORTED or after is UNSUPPORTED:
        # Binary or unknown column types are never serialized by object representation.
        return FieldChange(NOT_CAPTURED, NOT_CAPTURED)
    assert not isinstance(before, _Unsupported) and not isinstance(after, _Unsupported)
    if policy is FieldPolicy.REFERENCE_ONLY:
        # Revision-held content is referenced through the model's revision-pointer columns.
        return FieldChange(
            MISSING if before is MISSING else NOT_CAPTURED,
            MISSING if after is MISSING else NOT_CAPTURED,
        )
    if policy is FieldPolicy.REDACT:
        return FieldChange(before, after)
    return FieldChange(_bounded(before), _bounded(after))


def _bounded(value: AuditValue) -> AuditValue:
    # Over-long text or JSON is marked omitted instead of silently truncated.
    if isinstance(value, str | list | dict):
        try:
            build_changes_probe(value)
        except AuditPayloadError:
            return OMITTED
    return value


def build_changes_probe(value: AuditValue) -> None:
    from app.audit.changes import serialize_value

    serialize_value(value)


def field_changes(
    table: str,
    before: Row | None,
    after: Row | None,
    fields: Sequence[str],
) -> dict[str, FieldChange]:
    """Old/new values for changed fields; sides that do not exist are MISSING."""
    result: dict[str, FieldChange] = {}
    for name in fields:
        old: AuditValue | _Unsupported = (
            MISSING if before is None else normalize(before.get(name, MISSING))
        )
        new: AuditValue | _Unsupported = (
            MISSING if after is None else normalize(after.get(name, MISSING))
        )
        if before is not None and name not in before:
            old = NOT_CAPTURED
        if after is not None and name not in after:
            new = NOT_CAPTURED
        # Unchanged persisted values never produce a misleading difference.
        if (
            before is not None
            and after is not None
            and not isinstance(old, _Unsupported | type(NOT_CAPTURED))
            and old == new
            and type(old) is type(new)
        ):
            continue
        result[name] = _value_change(table, name, old, new)
    return _fit(table, result)


def _fit(table: str, changes: dict[str, FieldChange]) -> dict[str, FieldChange]:
    """Keep the payload inside its size bound by omitting the largest values first."""
    while changes:
        size = len(json.dumps(build_changes(table, changes), default=str))
        if size <= MAX_CHANGES_BYTES:
            return changes
        largest = max(
            (n for n, c in changes.items() if c.after is not OMITTED),
            key=lambda n: len(repr(changes[n])),
            default=None,
        )
        if largest is None:
            raise AuditPayloadError("Audit changes cannot be reduced to the size bound")
        changes[largest] = FieldChange(OMITTED, OMITTED)
    return changes


def describe(
    table: str,
    identity: str,
    operation: str,
    fields: Sequence[str],
    governance: Mapping[str, object],
) -> str:
    """Human-readable summary kept in the legacy format for existing consumers."""
    summary = f"{operation} {table} [{identity}]"
    if fields:
        summary += f"; fields: {', '.join(sorted(fields))}"
    if governance:
        details = f"; governance: {json.dumps(governance, sort_keys=True, default=str)}"
        if len(summary) + len(details) <= MAX_DESCRIPTION_CHARS:
            return summary + details
        # Keep large authority changes in structured audit fields without rejecting the business write.
        summary += "; see structured changes for governance details"
    if len(summary) > MAX_DESCRIPTION_CHARS:
        return summary[: MAX_DESCRIPTION_CHARS - 3] + "..."
    return summary


def build_event(
    policy: AuditModelPolicy,
    context: AuditContext,
    operation: AuditOperation,
    identity: str,
    subjects: tuple[AuditSubject, ...],
    fields: Sequence[str],
    before: Row | None,
    after: Row | None,
    governance: Mapping[str, object],
    attribution_row: Row,
    *,
    expression_fields: Sequence[str] = (),
) -> AuditEvent:
    """Assemble the event for one changed row under its model's retention policy."""
    data_domain_id, application_domain_id = attribution(policy, attribution_row)
    compact = policy.compact and context.source in _COMPACT_SOURCES
    changes: dict[str, FieldChange] = {}
    metadata: dict[str, object] | None = None
    if compact:
        metadata = {"compact": True, "fields": sorted(fields)[:100]}
    else:
        changes = field_changes(policy.table, before, after, fields)
        # SQL expressions have no known result, so the after-value is explicitly unknown.
        for name in expression_fields:
            changes[name] = FieldChange(
                changes[name].before if name in changes else NOT_CAPTURED, NOT_CAPTURED
            )
    return AuditEvent(
        category="mutation",
        operation=operation,
        subjects=subjects,
        description=describe(policy.table, identity, operation, fields, governance),
        object_type=policy.table,
        object_id=identity,
        change_model=policy.table if changes else None,
        field_changes=changes,
        metadata=metadata,
        data_domain_id=data_domain_id,
        application_domain_id=application_domain_id,
    )
