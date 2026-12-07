"""Verify Asset issue routing against optional Source System domain associations."""

import pytest
from fastapi import HTTPException

from app.data_issues.schemas import SubjectWrite
from app.data_issues.service import asset_source_issue_links
from app.source_systems.model import SourceSystem


def source(
    *, data_domain_id: int | None, application_domain_id: int | None
) -> SourceSystem:
    # Unpersisted Source metadata is enough to exercise the issue-routing business rule.
    return SourceSystem(
        id=3,
        code="warehouse",
        name="Customer warehouse",
        source_type="mysql",
        data_domain_id=data_domain_id,
        application_domain_id=application_domain_id,
    )


def test_assigned_source_requires_its_data_domain_and_links_application_context() -> (
    None
):
    # An Application Domain is recorded as context; it never replaces Data Domain triage.
    system = source(data_domain_id=21, application_domain_id=8)
    primary = [SubjectWrite(subject_type="asset", subject_id=1339, role="PRIMARY")]
    with pytest.raises(HTTPException) as caught:
        asset_source_issue_links(system, 22, primary)
    assert caught.value.status_code == 422
    assert asset_source_issue_links(system, 21, primary) == [
        {"source_system_id": 3},
        {"application_domain_id": 8},
    ]


def test_enterprise_shared_source_allows_chosen_domain_without_application_domain() -> (
    None
):
    # A Source with no Data Domain or Application Domain still preserves its own identity.
    system = source(data_domain_id=None, application_domain_id=None)
    primary = [SubjectWrite(subject_type="asset", subject_id=1339, role="PRIMARY")]
    assert asset_source_issue_links(system, 22, primary) == [{"source_system_id": 3}]
    assert asset_source_issue_links(None, 22, primary) == []


def test_existing_source_context_is_not_linked_twice() -> None:
    # Reporters may include valid related subjects without receiving duplicate affected links.
    system = source(data_domain_id=21, application_domain_id=8)
    subjects = [
        SubjectWrite(subject_type="asset", subject_id=1339, role="PRIMARY"),
        SubjectWrite(subject_type="source_system", subject_id=3, role="AFFECTED"),
        SubjectWrite(subject_type="application_domain", subject_id=8, role="AFFECTED"),
    ]
    assert asset_source_issue_links(system, 21, subjects) == []
