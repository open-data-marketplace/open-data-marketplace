"""Composed issue receipts on the existing rollback-only isolated PostgreSQL fixture."""

import pytest
from fastapi import HTTPException
from sqlalchemy import update

from app.data_issues.model import DataIssue
from app.investigations import composition, service
from tests.agent.test_agent_issue_evidence_mysql import issue_world as issue_world
from tests.agent.test_agent_issue_evidence_mysql import pytestmark as pytestmark


def test_real_owned_issue_composition_reauthorizes_parent_and_revocation(issue_world):
    # The same physical evidence table stores the parent and child; no alternate storage is created.
    w = issue_world
    child = composition.compose("general", w.conversation, w.owner, [w.reference])
    receipt = service.evidence("general", w.conversation, child, w.owner)
    assert receipt.source_capability == "composed_evidence"
    assert composition.Provenance.model_validate(
        receipt.payload["provenance"]
    ).parent_evidence_refs == [w.reference]
    with w.sessions() as db, db.begin():
        db.execute(
            update(DataIssue).where(DataIssue.id == w.issue).values(reporter_id=None)
        )
    with pytest.raises(HTTPException) as error:
        service.evidence("general", w.conversation, child, w.owner)
    assert error.value.status_code == 404
