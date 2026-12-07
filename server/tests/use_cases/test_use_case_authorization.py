from unittest.mock import MagicMock

import pytest

from app.authorization import domain_scope, policy
from app.authorization.permission_reference import PERMISSION_REFERENCE
from app.domains.model import Domain
from app.use_cases.model import UseCase
from app.users.model import User


def test_use_case_role_reference_matches_shared_policy(monkeypatch: pytest.MonkeyPatch):
    # Compare the documented grants to the policy used by individual capabilities and writes.
    reference = next(
        entry
        for entry in PERMISSION_REFERENCE.experiences
        if entry.label == "Use Cases"
    )
    actions = {action.name: action for action in reference.actions}
    db = MagicMock()
    db.get.return_value = Domain(id=7, functional_owner_id=2)
    use_case = UseCase(domain_id=7, use_case_owner_id=1)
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
        decisions = {
            "can_create_use_case": policy.can_create_use_case(db, actor, 7),
            "can_manage_use_case": policy.can_manage_use_case(db, use_case, actor),
            "can_transfer_use_case_ownership": policy.can_transfer_use_case_ownership(
                actor
            ),
        }
        for permission, granted in decisions.items():
            assert granted == (role.id in actions[permission].grants)
        if role.scope == "data_domain":
            assert not policy.can_create_use_case(db, actor, 8)


def test_functional_owner_and_named_use_case_owner_have_different_rights():
    # A functional owner can author in their domain without a responsibility row.
    db = MagicMock()
    db.scalar.return_value = None
    db.get.side_effect = lambda _model, identifier: Domain(
        id=identifier, functional_owner_id=2 if identifier == 7 else 9
    )
    use_case = UseCase(domain_id=7, use_case_owner_id=1)
    functional_owner = User(id=2, role="guest")
    named_owner = User(id=1, role="guest")
    assert policy.can_create_use_case(db, functional_owner, 7)
    assert policy.can_manage_use_case(db, use_case, functional_owner)
    assert not policy.can_create_use_case(db, functional_owner, 8)
    assert not policy.can_transfer_use_case_ownership(functional_owner)
    assert not policy.can_manage_use_case(db, use_case, named_owner)
