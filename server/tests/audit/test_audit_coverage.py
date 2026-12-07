"""The model-to-subject registry must classify every table and reach all 14 subjects."""

from app.audit.changes import FieldChange, build_changes
from app.audit.coverage import COVERAGE, Coverage, unclassified_tables
from app.audit.vocabulary import AUDIT_SUBJECT_TYPES
from app.core.database import model_registry  # noqa: F401


def test_scan_ownership_tokens_are_redacted_from_audit_changes() -> None:
    # Historical receipts retain their privacy rules even though new operational scans are excluded.
    assert COVERAGE["source_system_sync_run"].coverage is Coverage.EXCLUDED
    assert COVERAGE["application_catalog_scan_request"].coverage is Coverage.EXCLUDED
    changes = build_changes(
        "source_system_sync_run",
        {"lease_token": FieldChange(None, "synthetic-private-claim")},
    )
    assert changes["lease_token"] == {"changed": True, "value_policy": "redacted"}
    assert "synthetic-private-claim" not in str(changes)


def test_every_mapped_table_has_an_explicit_audit_classification() -> None:
    # A new model must be classified deliberately; nothing defaults to "excluded".
    assert unclassified_tables() == []


def test_every_exclusion_documents_its_reason() -> None:
    missing = [
        table
        for table, policy in COVERAGE.items()
        if policy.coverage is Coverage.EXCLUDED and not policy.reason.strip()
    ]
    assert missing == []


def test_all_canonical_subjects_have_a_covered_model() -> None:
    # Subjects may be reached directly, through a parent resolver or as a related subject.
    reached: set[str] = set()
    for policy in COVERAGE.values():
        if policy.coverage is Coverage.EXCLUDED:
            continue
        if policy.subject is not None:
            reached.add(policy.subject.type)
        reached.update(spec.type for spec in policy.related)
    assert set(AUDIT_SUBJECT_TYPES) <= reached


def test_every_canonical_subject_has_a_primary_model() -> None:
    primary = {
        policy.subject.type
        for policy in COVERAGE.values()
        if policy.coverage is not Coverage.EXCLUDED and policy.subject is not None
    }
    assert set(AUDIT_SUBJECT_TYPES) <= primary
