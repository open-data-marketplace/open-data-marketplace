from unittest.mock import MagicMock

import pytest

from app.authorization import domain_scope, policy
from app.authorization.permission_reference import PERMISSION_REFERENCE
from app.domains.model import Domain
from app.users.model import User


def test_data_domain_reference_matches_exact_domain_role_grants(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Each role column reflects the exact domain, independent of unrelated assignments.
    reference = next(
        entry
        for entry in PERMISSION_REFERENCE.experiences
        if entry.label == "Data Domains"
    )
    actions = {action.name: action for action in reference.actions}
    db = MagicMock()
    for role in PERMISSION_REFERENCE.roles:
        actor = User(id=1, role=role.id if role.scope == "platform" else "guest")
        assigned_roles = {role.id} if role.scope == "data_domain" else set()
        domain = Domain(
            id=5, functional_owner_id=1 if role.id == "data_domain_owner" else 2
        )
        monkeypatch.setattr(
            domain_scope,
            "has_domain_responsibility",
            lambda _db, _actor, domain_id, roles, assigned_roles=assigned_roles: (
                domain_id == 5 and not assigned_roles.isdisjoint(roles)
            ),
        )
        checks = {
            "can_create_domain": policy.can_create_domain(actor),
            "can_create_subdomain": policy.can_create_subdomain(domain, actor),
            "can_manage_domain_record": policy.can_manage_domain_record(
                db, domain, actor
            ),
            "can_manage_domain_stewards": policy.can_manage_domain_stewards(
                db, domain, actor
            ),
            "can_reparent_data_domain": policy.can_manage_domain(domain, actor),
            "can_transfer_data_domain_ownership": policy.can_transfer_data_domain_ownership(
                actor
            ),
            "can_read_shared_data_domain_activity": policy.can_read_shared_data_domain_activity(
                db, domain, actor
            ),
        }
        for permission, granted in checks.items():
            assert granted == (role.id in actions[permission].grants)


def test_parent_ownership_grants_record_maintenance_without_child_governance():
    # A parent owner can directly maintain a child record, while its roster stays independently governed.
    actor = User(id=1, role="guest")
    parent = Domain(id=5, functional_owner_id=1)
    child = Domain(id=6, functional_owner_id=2, parent_domain_id=5)
    grandchild = Domain(id=7, functional_owner_id=2, parent_domain_id=6)
    db = MagicMock()
    db.get.side_effect = lambda _model, identity: {5: parent, 6: child}.get(identity)
    db.scalar.return_value = None

    assert policy.can_create_subdomain(parent, actor)
    assert policy.can_manage_domain_record(db, child, actor)
    assert not policy.can_create_subdomain(child, actor)
    assert not policy.can_manage_domain(child, actor)
    assert not policy.can_manage_domain_stewards(db, child, actor)
    assert not policy.can_read_shared_data_domain_activity(db, child, actor)
    assert not policy.can_manage_domain_record(db, grandchild, actor)
