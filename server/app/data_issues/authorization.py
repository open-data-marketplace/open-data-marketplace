"""Role grants and contextual authority for human Data Issue actions."""

from enum import StrEnum

from app.authorization.domain_scope import GOVERNANCE_ROLES, PUBLICATION_ROLES
from app.data_issues.model import DataIssue
from app.users.model import User
from app.users.roles import ADMIN_ROLES


class DataIssuePermission(StrEnum):
    # Keep permission identifiers independent of existing API workflow command names.
    EDIT = "can_edit_data_issue"
    SUBJECTS = "can_manage_data_issue_subjects"
    TRIAGE = "can_triage_data_issue"
    ASSIGN = "can_assign_data_issue_accountability"
    MANAGE = "can_manage_data_issue_remediation"
    VERIFY = "can_verify_data_issue"
    RISK = "can_accept_data_issue_risk"


# Both the authorization service and the read-only reference use these role grants.
DATA_ISSUE_PARTICIPATION_ROLES = (*ADMIN_ROLES, *GOVERNANCE_ROLES)
DATA_ISSUE_PERMISSION_ROLES: dict[DataIssuePermission, tuple[str, ...]] = {
    DataIssuePermission.EDIT: DATA_ISSUE_PARTICIPATION_ROLES,
    DataIssuePermission.SUBJECTS: DATA_ISSUE_PARTICIPATION_ROLES,
    DataIssuePermission.TRIAGE: DATA_ISSUE_PARTICIPATION_ROLES,
    DataIssuePermission.ASSIGN: (*ADMIN_ROLES, *PUBLICATION_ROLES),
    DataIssuePermission.MANAGE: DATA_ISSUE_PARTICIPATION_ROLES,
    DataIssuePermission.VERIFY: (*ADMIN_ROLES, *PUBLICATION_ROLES),
    DataIssuePermission.RISK: (*ADMIN_ROLES, "data_domain_owner"),
}


def issue_rights(
    actor: User, issue: DataIssue, domain_roles: set[str]
) -> dict[DataIssuePermission, bool]:
    # Callers have already loaded responsibilities for the issue's exact Data Domain.
    roles = domain_roles | {actor.role}
    rights = {
        permission: not roles.isdisjoint(grants)
        for permission, grants in DATA_ISSUE_PERMISSION_ROLES.items()
    }
    # The reporter can refine intake, while the accountable owner can manage remediation.
    if issue.reporter_id == actor.id and issue.status in {"NEW", "TRIAGE"}:
        rights[DataIssuePermission.EDIT] = True
        rights[DataIssuePermission.SUBJECTS] = True
    if issue.owner_id == actor.id:
        rights[DataIssuePermission.MANAGE] = True
    return rights
