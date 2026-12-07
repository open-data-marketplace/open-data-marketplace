"""Structured audit contract: vocabulary, events, value serialization and retention."""

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum

import pytest
from pydantic import ValidationError

from app.audit.changes import (
    MAX_CHANGES_BYTES,
    MISSING,
    NOT_CAPTURED,
    AuditPayloadError,
    AuditReference,
    FieldChange,
    RevisionReference,
    bounded_json,
    build_changes,
    serialize_value,
)
from app.audit.events import AuditEvent, AuditEventError, AuditSubject
from app.audit.model import AuditRecord, AuditRecordSubject
from app.audit.policy import (
    FIELD_POLICIES,
    SENSITIVE_NAME_PATTERN,
    FieldPolicy,
    UnregisteredAuditModelError,
    resolve_field_policy,
)
from app.audit.schemas import AuditLogEntry
from app.audit.vocabulary import (
    AUDIT_EVENT_CATEGORIES,
    AUDIT_OPERATIONS,
    AUDIT_SUBJECT_TYPES,
)

PRIMARY = AuditSubject("business_term", "42", "primary")


def event(**overrides: object) -> AuditEvent:
    values: dict[str, object] = {
        "category": "mutation",
        "operation": "update",
        "subjects": (PRIMARY,),
        "description": "update business_term [42]",
    }
    return AuditEvent(**(values | overrides))  # type: ignore[arg-type]


def test_fourteen_canonical_subject_types_are_exact():
    assert len(AUDIT_SUBJECT_TYPES) == 14
    assert set(AUDIT_SUBJECT_TYPES) == {
        "user",
        "data_domain",
        "application_domain",
        "data_product",
        "use_case",
        "data_use_contract",
        "business_term",
        "glossary",
        "data_asset",
        "critical_data_element",
        "data_issue",
        "data_quality",
        "classification",
        "tag",
    }
    assert AUDIT_EVENT_CATEGORIES == ("mutation", "business", "security", "operational")
    assert {"create", "update", "delete", "import", "publish", "restore"} <= set(
        AUDIT_OPERATIONS
    )


@pytest.mark.parametrize("subject_type", AUDIT_SUBJECT_TYPES)
def test_every_subject_type_is_accepted(subject_type: str):
    assert AuditSubject(subject_type, "1", "primary").type == subject_type  # type: ignore[arg-type]


def test_unknown_subjects_operations_and_categories_are_rejected():
    with pytest.raises(AuditEventError):
        AuditSubject("table", "1", "primary")  # type: ignore[arg-type]
    with pytest.raises(AuditEventError):
        event(operation="drop")
    with pytest.raises(AuditEventError):
        event(category="debug")
    with pytest.raises(AuditEventError):
        event(source="browser")


def test_subject_ids_are_stable_printable_strings():
    for bad in ("", " 1", "1\n2", "x" * 256):
        with pytest.raises(AuditEventError):
            AuditSubject("user", bad)
    assert AuditSubject("data_asset", "mysql://src/db/table/col")


def test_event_requires_exactly_one_primary_and_no_duplicates():
    related = AuditSubject("glossary", "7", "related")
    assert event(subjects=(PRIMARY, related)).primary == PRIMARY
    with pytest.raises(AuditEventError):
        event(subjects=(related,))
    with pytest.raises(AuditEventError):
        event(subjects=(PRIMARY, AuditSubject("glossary", "7", "primary")))
    with pytest.raises(AuditEventError):
        event(subjects=(PRIMARY, AuditSubject("business_term", "42", "affected")))
    with pytest.raises(AuditEventError):
        event(subjects=())


def test_mutation_events_cannot_record_failure_and_identifiers_are_opaque():
    with pytest.raises(AuditEventError):
        event(outcome="failure")
    assert event(category="security", outcome="denied", operation="authorize")
    # Security events must describe a refusal, not a successful business operation.
    with pytest.raises(AuditEventError):
        event(category="security", outcome="denied")
    with pytest.raises(AuditEventError):
        event(correlation_id="has spaces and ; sql")
    with pytest.raises(AuditEventError):
        event(field_changes={"name": FieldChange("a", "b")})


def test_serialization_keeps_types_and_distinguishes_absent_states():
    assert serialize_value("") == {"present": True, "type": "string", "value": ""}
    assert serialize_value(None) == {"present": True, "type": "null", "value": None}
    assert serialize_value(MISSING) == {"present": False, "reason": "missing"}
    assert serialize_value(NOT_CAPTURED) == {"present": False, "reason": "not_captured"}
    assert serialize_value(True)["type"] == "boolean"
    assert serialize_value(7) == {"present": True, "type": "integer", "value": 7}
    assert serialize_value(date(2026, 1, 31))["value"] == "2026-01-31"
    assert (
        len({str(serialize_value(v)) for v in ("", None, MISSING, NOT_CAPTURED)}) == 4
    )


def test_decimals_keep_precision_and_datetimes_are_utc():
    precise = Decimal("12345678901234567890.123456789012345")
    assert serialize_value(precise)["value"] == "12345678901234567890.123456789012345"
    assert serialize_value(Decimal("1E+3"))["value"] == "1000"
    with pytest.raises(AuditPayloadError):
        serialize_value(Decimal("NaN"))
    local = datetime(2026, 3, 1, 12, 0, tzinfo=timezone(timedelta(hours=2)))
    assert serialize_value(local)["value"] == "2026-03-01T10:00:00.000000Z"
    with pytest.raises(AuditPayloadError):
        serialize_value(datetime(2026, 3, 1, 12, 0))


def test_enums_references_revisions_and_json_use_stable_forms():
    class Status(Enum):
        DRAFT = "draft"

    assert serialize_value(Status.DRAFT) == {
        "present": True,
        "type": "enum",
        "value": "draft",
    }
    assert serialize_value(AuditReference("user", 5))["value"] == "5"
    revision = serialize_value(RevisionReference("business_term_revision", 9, "ab"))
    assert revision["revision_id"] == "9" and revision["content_hash"] == "ab"
    assert serialize_value({"a": [1, "x", None, True]})["type"] == "json"


def test_unsupported_values_and_oversized_payloads_fail_instead_of_degrading():
    for bad in (object(), 1.5, {1: "x"}, {"a": {1, 2}}, b"bytes"):
        with pytest.raises(AuditPayloadError):
            serialize_value(bad)  # type: ignore[arg-type]
    with pytest.raises(AuditPayloadError):
        serialize_value("x" * 5000)
    nested: object = "leaf"
    for _ in range(10):
        nested = [nested]
    with pytest.raises(AuditPayloadError):
        serialize_value(nested)  # type: ignore[arg-type]
    with pytest.raises(AuditPayloadError):
        bounded_json({"k": "x" * (MAX_CHANGES_BYTES + 1)}, MAX_CHANGES_BYTES, "changes")


def test_structured_json_masks_secret_keys():
    value = serialize_value({"api_key": "sk-live", "note": "ok"})["value"]
    assert value == {"api_key": {"value_policy": "redacted"}, "note": "ok"}
    metadata = bounded_json({"password": "pw", "n": 1}, 1024, "metadata")
    assert metadata == {"password": {"value_policy": "redacted"}, "n": 1}


def test_changes_follow_field_policy_and_never_store_sensitive_values():
    changes = build_changes(
        "users",
        {
            "role": FieldChange("guest", "admin"),
            "password": FieldChange("old-secret-pw", "new-secret-pw"),
            "email": FieldChange("a@example.test", "a@example.test"),
            "unreviewed_token_hash": FieldChange(NOT_CAPTURED, "abc"),
        },
    )
    assert changes["role"] == {
        "before": {"present": True, "type": "string", "value": "guest"},
        "after": {"present": True, "type": "string", "value": "admin"},
    }
    assert changes["password"] == {"changed": True, "value_policy": "redacted"}
    assert changes["email"] == {"changed": False, "value_policy": "redacted"}
    assert changes["unreviewed_token_hash"] == {
        "changed": True,
        "value_policy": "redacted",
    }
    rendered = str(changes)
    assert "secret-pw" not in rendered and "example.test" not in rendered


def test_revision_backed_fields_accept_only_references():
    revision = RevisionReference("business_term_revision", 3)
    changes = build_changes(
        "business_term", {"definition": FieldChange(MISSING, revision)}
    )
    assert changes["definition"]["after"]["type"] == "revision"  # type: ignore[index]
    with pytest.raises(AuditPayloadError):
        build_changes("business_term", {"definition": FieldChange("a", "b")})


def test_unregistered_models_fail_closed_and_registry_is_consistent():
    with pytest.raises(UnregisteredAuditModelError):
        build_changes("not_reviewed", {"name": FieldChange("a", "b")})
    # Unlisted fields of reviewed models default to the private policy.
    assert resolve_field_policy("users", "something_new") is FieldPolicy.REDACT
    # Only explicitly reviewed counters may be captured despite a sensitive-looking name.
    # Revision content hashes identify immutable public-to-reviewer content, not secrets.
    allowed = {
        ("source_system_connection", "credential_version"),
        # Attribution stores only the credential row reference, never its secret or hash.
        ("application_catalog_scan_request", "credential_id"),
        ("data_use_contract_revision", "content_hash"),
        # A category label of the evidence, never its content.
        ("data_issue_evidence", "evidence_type"),
    }
    for model, policy in FIELD_POLICIES.items():
        for name, value in policy.fields.items():
            if value is FieldPolicy.CAPTURE and (model, name) not in allowed:
                assert not SENSITIVE_NAME_PATTERN.search(name), (model, name)


def test_legacy_rows_serialize_without_structured_fields():
    entry = AuditLogEntry.model_validate(
        {
            "id": 1,
            "timestamp": datetime(2026, 1, 1),
            "actor_kind": "user",
            "user_id": 1,
            "username": None,
            "email": None,
            "agent_id": None,
            "agent_name": None,
            "operation": "import",
            "object_type": "glossary_excel_import_commit",
            "object_id": "x",
            "description": "legacy",
            "schema_version": None,
        }
    )
    assert entry.operation == "import" and entry.schema_version == 1
    assert entry.changes is None and entry.subject_type is None
    assert entry.timestamp.tzinfo == UTC
    with pytest.raises(ValidationError):
        AuditLogEntry.model_validate({**entry.model_dump(), "operation": "drop"})


def test_model_columns_and_association_shape():
    columns = AuditRecord.__table__.c
    for name in (
        "event_id",
        "schema_version",
        "event_category",
        "subject_type",
        "subject_id",
        "changes",
        "event_metadata",
        "transaction_id",
        "sequence_no",
        "data_domain_id",
        "application_domain_id",
    ):
        assert columns[name].nullable
    assert list(columns.keys())[-2:] == ["created_at", "updated_at"]
    assert not AuditRecord.__table__.foreign_keys
    association = AuditRecordSubject.__table__
    # The association never stores the event; it only references it.
    assert {c.name for c in association.c} == {
        "id",
        "audit_record_id",
        "subject_type",
        "subject_id",
        "relationship",
        "primary_audit_record_id",
        "created_at",
        "updated_at",
    }
    assert not {fk.column.table.name for fk in association.foreign_keys} - {
        "audit_record"
    }
