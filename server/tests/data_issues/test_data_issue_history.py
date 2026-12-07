"""Business-facing history projections exclude storage details and preserve identity."""

import pytest
from fastapi import HTTPException

from app.data_issues.history import project, stage_fields


def test_history_collections_are_keyed_by_identity_not_list_position() -> None:
    # Reordering work is not an edit; removing work leaves precisely that action's fields.
    actions = [
        {"id": 12, "title": "Correct identifiers", "description": "Original wording"},
        {
            "id": 15,
            "title": "Validate corrections",
            "description": "Compare policy data",
        },
    ]
    original = project({"actions": actions}, lambda key, identity: "Known person")
    reordered = project(
        {"actions": list(reversed(actions))}, lambda key, identity: "Known person"
    )
    assert original == reordered
    remaining = project({"actions": [actions[1]]}, lambda key, identity: "Known person")
    assert set(original) - set(remaining) == {
        "actions.12.title",
        "actions.12.description",
    }
    with pytest.raises(HTTPException, match="identity"):
        project(
            {"actions": [{"title": "No stable identity"}]}, lambda key, identity: ""
        )


def test_history_formatting_keeps_plain_values_and_excludes_private_metadata() -> None:
    # Names and URLs are plain text, not enum labels or executable markup.
    fields = project(
        {
            "status": "IN_PROGRESS",
            "has_dependencies": False,
            "description": "<img src=x onerror=alert(1)>",
            "row_version": 44,
            "created_at": "2026-10-29T00:00:00Z",
            "evidence": [
                {
                    "id": 3,
                    "attachment_filename": "policy_identifiers.csv",
                    "attachment_ref": "/private/opaque/path",
                    "updated_at": "today",
                }
            ],
        },
        lambda key, identity: "Resolved label",
    )
    assert fields["status"].display == "In progress"
    assert fields["has_dependencies"].display == "No"
    assert fields["description"].display == "<img src=x onerror=alert(1)>"
    assert fields["evidence.3.attachment_filename"].display == "policy_identifiers.csv"
    assert set(fields) == {
        "status",
        "has_dependencies",
        "description",
        "evidence.3.attachment_filename",
    }


def test_history_subject_role_changes_keep_the_entity_name() -> None:
    # A role-only change still identifies the affected catalogue entity, not an anonymous collection row.
    fields = project(
        {"subjects": [{"id": 4, "asset_id": 12, "role": "ROOT_CAUSE"}]},
        lambda key, identity: "Policy identifiers",
    )
    assert (
        fields["subjects.4.role"].label == "Affected entity: Policy identifiers / Role"
    )
    assert fields["subjects.4.role"].display == "Root cause"
    assert fields["subjects.4.entity"].display == "Policy identifiers"


def test_history_evidence_retains_result_and_term_revision_identifiers() -> None:
    # Historical evidence stays readable without resolving immutable IDs as catalogue entities.
    def resolve(key: str, identity: int) -> str:
        pytest.fail(f"Evidence reference must not resolve a catalogue subject: {key}")

    fields = project(
        {"evidence": [{"id": 3, "result_id": 59, "business_term_revision_id": 17}]},
        resolve,
    )
    assert fields["evidence.3.result_id"].raw == 59
    assert fields["evidence.3.result_id"].display == "59"
    assert fields["evidence.3.business_term_revision_id"].raw == 17
    assert fields["evidence.3.business_term_revision_id"].display == "17"


def test_resolution_uses_saved_closure_identity_and_stage_snapshot() -> None:
    # Successful verification displays closure fields as resolution without rewriting older snapshots.
    snapshot = {
        "closure_outcome": "REMEDIATED",
        "resolution_summary": "Corrected identifiers.",
        "closed_at": "2026-10-31T20:00:00",
        "closed_by": 7,
    }
    fields = project(snapshot, lambda key, identity: "Reviewing owner")
    assert fields["closed_by"].label == "Resolved by"
    assert fields["closed_by"].display == "Reviewing owner"
    assert fields["closed_at"].kind == "date"
    captured = {
        field.field: field
        for field in stage_fields(snapshot, fields, "VERIFICATION", {})
    }
    assert captured["closed_at"].label == "Resolved at"
    assert captured["resolution_summary"].value == "Corrected identifiers."


def test_stage_fields_follow_conditional_forms_and_planned_action_columns() -> None:
    # Planning excludes execution results and cancelled plan rows; triage respects its recorded answers.
    snapshot = {
        "category": "QUALITY",
        "quality_dimension": "ACCURACY",
        "non_quality_issue_type": "ACCESS",
        "related_issue_id": None,
        "has_dependencies": False,
        "dependency_description": "Obsolete dependency",
        "actions": [
            {
                "id": 1,
                "title": "Original plan",
                "status": "TODO",
                "completion_summary": "Later result",
            },
            {"id": 2, "title": "Removed work", "status": "CANCELLED"},
        ],
    }
    values = project(snapshot, lambda key, identity: "Known person")
    triage = {
        field.field: field.value
        for field in stage_fields(snapshot, values, "TRIAGE", {})
    }
    assert triage["is_quality"] == "Yes"
    assert triage["is_new"] == "Yes"
    assert "non_quality_issue_type" not in triage
    planned = {field.field for field in stage_fields(snapshot, values, "PLANNED", {})}
    assert "actions.1.title" in planned
    assert "actions.1.completion_summary" not in planned
    assert "actions.2.title" not in planned
    assert "dependency_description" not in planned
