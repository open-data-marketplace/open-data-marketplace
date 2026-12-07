"""Audit schema stays content-free and discoverable by Alembic."""

from app.audit.model import AuditRecord
from app.core.database.model_registry import __all__ as registered_models


def test_audit_model_has_durable_identity_and_no_content_columns():
    # No account or object cascade can remove receipts or leak profile/credential values.
    assert "AuditRecord" in registered_models
    table = AuditRecord.__table__
    assert not table.foreign_keys
    assert list(table.columns.keys())[-2:] == ["created_at", "updated_at"]
    assert set(table.columns.keys()) == {
        "id",
        "timestamp",
        "actor_kind",
        "user_id",
        "agent_id",
        "application_id",
        "operation",
        "object_type",
        "object_id",
        "description",
        "created_at",
        "updated_at",
        # Versioned structured-event columns are nullable extensions of the legacy receipt.
        "event_id",
        "schema_version",
        "event_category",
        "on_behalf_of_user_id",
        "actor_id",
        "credential_id",
        "subject_type",
        "subject_id",
        "changes",
        "event_metadata",
        "request_id",
        "correlation_id",
        "transaction_id",
        "operation_id",
        "sequence_no",
        "source",
        "outcome",
        "data_domain_id",
        "application_domain_id",
    }
    assert not table.c.timestamp.nullable
    assert (
        table.c.user_id.nullable
    )  # Independent agents never impersonate human issuers.
