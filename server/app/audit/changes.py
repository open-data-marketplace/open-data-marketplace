"""Versioned, size-bounded JSON describing how audited fields changed.

Each field entry is one of:

* ``{"before": <state>, "after": <state>}`` for retained values, or
* ``{"changed": true, "value_policy": "redacted"}`` when the value is secret/private.

A ``<state>`` always says whether the value exists, so a missing field, a NULL, an
empty string and a value that was simply not captured never look the same. Old
values are never guessed from new state.
"""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from typing import Final, Literal

from app.audit.metrics import record_metric
from app.audit.policy import (
    SENSITIVE_NAME_PATTERN,
    FieldPolicy,
    resolve_field_policy,
)

# Bounds keep one event from turning the audit table into a content store.
MAX_STRING_CHARS: Final = 4096
MAX_JSON_DEPTH: Final = 6
MAX_JSON_ITEMS: Final = 200
MAX_CHANGES_BYTES: Final = 32 * 1024
MAX_METADATA_BYTES: Final = 8 * 1024


class AuditPayloadError(ValueError):
    """A value cannot be recorded faithfully, so no success event may be written."""

    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        record_metric("payload_size_violations", reason="payload")


class _Marker:
    """Singleton marker whose identity, not value, carries meaning."""

    def __init__(self, name: str) -> None:
        self._name = name

    def __repr__(self) -> str:
        return self._name


# The field does not exist in that state (for example, before a create).
MISSING: Final = _Marker("MISSING")
# The caller did not capture the value; it is not inferred from the other state.
NOT_CAPTURED: Final = _Marker("NOT_CAPTURED")


# The value was captured but is too large to retain faithfully; it is never truncated.
OMITTED: Final = _Marker("OMITTED")


@dataclass(frozen=True)
class AuditReference:
    """Foreign-key style pointer to another record, kept as a stable string."""

    reference_type: str
    reference_id: str | int


@dataclass(frozen=True)
class RevisionReference:
    """Pointer to immutable revision/release content instead of copying that content."""

    revision_type: str
    revision_id: str | int
    content_hash: str | None = None


type AuditValue = (
    str
    | int
    | bool
    | Decimal
    | datetime
    | date
    | Enum
    | AuditReference
    | RevisionReference
    | list[object]
    | dict[str, object]
    | None
    | _Marker
)


@dataclass(frozen=True)
class FieldChange:
    """Caller-supplied before/after values; unsupplied sides stay not captured."""

    before: AuditValue = NOT_CAPTURED
    after: AuditValue = NOT_CAPTURED


def _utc_iso(value: datetime) -> str:
    # Naive datetimes have no defined zone, so recording them would invent semantics.
    if value.tzinfo is None:
        raise AuditPayloadError("Audited datetimes must be timezone-aware")
    text = value.astimezone(UTC).isoformat(timespec="microseconds")
    return text.replace("+00:00", "Z")


def _safe_json(value: object, depth: int = 0) -> object:
    # Structured values may hold only plain JSON data; secrets by key name are masked.
    if depth > MAX_JSON_DEPTH:
        raise AuditPayloadError("Structured audit values are nested too deeply")
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, str):
        if len(value) > MAX_STRING_CHARS:
            raise AuditPayloadError("An audited string exceeds the retained length")
        return value
    if isinstance(value, list):
        if len(value) > MAX_JSON_ITEMS:
            raise AuditPayloadError("A structured audit value has too many items")
        return [_safe_json(item, depth + 1) for item in value]
    if isinstance(value, dict):
        if len(value) > MAX_JSON_ITEMS:
            raise AuditPayloadError("A structured audit value has too many items")
        safe: dict[str, object] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise AuditPayloadError("Structured audit keys must be strings")
            safe[key] = (
                {"value_policy": "redacted"}
                if SENSITIVE_NAME_PATTERN.search(key)
                else _safe_json(item, depth + 1)
            )
        return safe
    raise AuditPayloadError(f"Unsupported audit value type: {type(value).__name__}")


def serialize_value(value: AuditValue) -> dict[str, object]:
    """Convert one supported value into its explicit, typed audit state."""
    if value is MISSING:
        return {"present": False, "reason": "missing"}
    if value is NOT_CAPTURED:
        return {"present": False, "reason": "not_captured"}
    if value is OMITTED:
        return {"present": False, "reason": "omitted_too_large"}
    if value is None:
        return {"present": True, "type": "null", "value": None}
    if isinstance(value, bool):
        return {"present": True, "type": "boolean", "value": value}
    if isinstance(value, Enum):
        if not isinstance(value.value, str | int) or isinstance(value.value, bool):
            raise AuditPayloadError("Audited enums need a string or integer value")
        return {"present": True, "type": "enum", "value": value.value}
    if isinstance(value, int):
        return {"present": True, "type": "integer", "value": value}
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise AuditPayloadError("Audited decimals must be finite")
        # A string keeps every digit; JSON numbers would round-trip through floats.
        return {"present": True, "type": "decimal", "value": format(value, "f")}
    if isinstance(value, datetime):
        return {"present": True, "type": "datetime", "value": _utc_iso(value)}
    if isinstance(value, date):
        return {"present": True, "type": "date", "value": value.isoformat()}
    if isinstance(value, str):
        return {"present": True, "type": "string", "value": _safe_json(value)}
    if isinstance(value, AuditReference):
        return {
            "present": True,
            "type": "reference",
            "reference_type": value.reference_type,
            "value": str(value.reference_id),
        }
    if isinstance(value, RevisionReference):
        revision: dict[str, object] = {
            "present": True,
            "type": "revision",
            "revision_type": value.revision_type,
            "revision_id": str(value.revision_id),
        }
        if value.content_hash is not None:
            revision["content_hash"] = value.content_hash
        return revision
    if isinstance(value, list | dict):
        return {"present": True, "type": "json", "value": _safe_json(value)}
    raise AuditPayloadError(f"Unsupported audit value type: {type(value).__name__}")


def _is_reference_or_absent(value: AuditValue) -> bool:
    # Revision-backed content may be absent or referenced, but never copied.
    return isinstance(value, AuditReference | RevisionReference | _Marker)


def build_changes(model: str, fields: dict[str, FieldChange]) -> dict[str, object]:
    """Apply the retention policy for ``model`` and serialize the allowed changes.

    Raises instead of silently dropping: a required value that cannot be recorded
    safely must stop the business operation rather than yield a misleading event.
    """
    result: dict[str, object] = {}
    for name, change in fields.items():
        policy = resolve_field_policy(model, name)
        if policy is FieldPolicy.REDACT:
            known = (
                change.before is not NOT_CAPTURED and change.after is not NOT_CAPTURED
            )
            # Compared in memory only; neither value nor a digest of it is stored.
            # When one side is unknown the change cannot be disproved, so report it.
            changed = (
                (type(change.before), change.before)
                != (type(change.after), change.after)
                if known
                else True
            )
            result[name] = {"changed": changed, "value_policy": "redacted"}
            continue
        if policy is FieldPolicy.REFERENCE_ONLY and not (
            _is_reference_or_absent(change.before)
            and _is_reference_or_absent(change.after)
        ):
            raise AuditPayloadError(
                f"Field '{name}' on '{model}' may only be audited by reference"
            )
        result[name] = {
            "before": serialize_value(change.before),
            "after": serialize_value(change.after),
        }
    return result


def bounded_json(
    value: dict[str, object] | None,
    limit: int,
    label: Literal["changes", "metadata"],
) -> dict[str, object] | None:
    """Validate JSON and reject, never truncate, payloads over the size limit."""
    if value is None:
        return None
    # Metadata is arbitrary caller data, so plain-JSON and secret-key rules apply too.
    safe = _safe_json(value) if label == "metadata" else value
    if not isinstance(safe, dict):
        raise AuditPayloadError(f"Audit {label} must be a JSON object")
    size = len(json.dumps(safe, separators=(",", ":"), ensure_ascii=False).encode())
    if size > limit:
        raise AuditPayloadError(f"Audit {label} exceed {limit} bytes")
    return safe
