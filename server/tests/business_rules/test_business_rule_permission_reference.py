from unittest.mock import MagicMock

import pytest

from app.authorization import domain_scope, policy
from app.authorization.permission_reference import PERMISSION_REFERENCE
from app.users.model import User


def test_rule_role_reference_matches_shared_management_authority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Rule lifecycle, accountability and links share the ordinary exact-domain editor grant.
    section = next(
        entry
        for entry in PERMISSION_REFERENCE.experiences
        if entry.label == "Business Rules"
    )
    actions = {action.name: action for action in section.actions}
    editor_actions = (
        "can_create_business_rule",
        "can_manage_business_rule",
        "can_publish_business_rule",
        "can_retire_business_rule",
        "can_move_business_rule",
        "can_assign_business_rule_accountability",
        "can_manage_business_rule_relationships",
        "can_manage_business_rule_check_evidence",
        "can_delete_business_rule_draft",
    )
    db = MagicMock()
    for role in PERMISSION_REFERENCE.roles:
        actor = User(id=1, role=role.id if role.scope == "platform" else "guest")
        assigned_roles = {role.id} if role.scope == "data_domain" else set()
        monkeypatch.setattr(
            domain_scope,
            "has_domain_responsibility",
            lambda _db, _actor, domain_id, roles, assigned_roles=assigned_roles: (
                domain_id == 7 and not assigned_roles.isdisjoint(roles)
            ),
        )
        granted = policy.can_manage_business_rule(db, actor, 7)
        assert all(
            granted == (role.id in actions[name].grants) for name in editor_actions
        )
        if role.scope == "data_domain":
            assert not policy.can_manage_business_rule(db, actor, 8)
