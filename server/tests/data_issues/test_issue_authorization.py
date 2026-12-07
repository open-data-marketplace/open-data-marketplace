from unittest.mock import MagicMock

import pytest

from app.authorization.permission_reference import PERMISSION_REFERENCE
from app.data_issues.authorization import DataIssuePermission, issue_rights
from app.data_issues.model import DataIssue
from app.data_issues.service import allowed_actions
from app.users.model import User


def test_role_grants_match_the_data_issue_permission_reference():
    # The published matrix and runtime must agree for a user with no issue-specific assignment.
    reference = next(
        item for item in PERMISSION_REFERENCE.experiences if item.label == "Data Issues"
    )
    actions = {action.name: action for action in reference.actions}
    issue = DataIssue(reporter_id=2, owner_id=3, status="NEW")
    for role in PERMISSION_REFERENCE.roles:
        actor = User(id=1, role=role.id if role.scope == "platform" else "guest")
        domain_roles = {role.id} if role.scope == "data_domain" else set()
        rights = issue_rights(actor, issue, domain_roles)
        assert all(
            granted == (role.id in actions[permission].grants)
            for permission, granted in rights.items()
        )


@pytest.mark.parametrize(
    ("actor_id", "status", "expected"),
    [
        (2, "NEW", {DataIssuePermission.EDIT, DataIssuePermission.SUBJECTS}),
        (2, "TRIAGE", {DataIssuePermission.EDIT, DataIssuePermission.SUBJECTS}),
        (2, "PLANNED", set()),
        (3, "VERIFICATION", {DataIssuePermission.MANAGE}),
        (1, "NEW", set()),
    ],
)
def test_issue_participation_grants_only_its_own_authority(actor_id, status, expected):
    # Reporter, owner and unrelated member permissions must stay distinct.
    actor = User(id=actor_id, role="guest")
    issue = DataIssue(reporter_id=2, owner_id=3, status=status)
    granted = {
        permission
        for permission, allowed in issue_rights(actor, issue, set()).items()
        if allowed
    }
    assert granted == expected


def test_issue_workflow_command_names_remain_stable():
    # Named permissions surface through the existing HTTP command vocabulary.
    actor = User(id=1, role="guest")
    issue = DataIssue(reporter_id=2, owner_id=3, status="VERIFICATION")
    rights = issue_rights(actor, issue, {"lead_data_steward"})
    commands = allowed_actions(MagicMock(), actor, issue, rights)
    assert {"reject_verification", "verify_and_close"} <= set(commands)
    assert "accept_risk" not in commands
