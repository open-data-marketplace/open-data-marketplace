from unittest.mock import MagicMock

import pytest

from app.application_domains.model import ApplicationDomain
from app.authorization import policy
from app.authorization.permission_reference import PERMISSION_REFERENCE
from app.source_systems import access
from app.source_systems.model import SourceSystem
from app.users.model import User


def test_source_and_domain_reference_follow_exact_and_branch_authority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Operations inherit down a Source's branch, while domain-record maintenance uses the exact owner.
    actions = {
        action.name: action
        for experience in PERMISSION_REFERENCE.experiences
        if experience.label in {"Source Systems", "Application Domains"}
        for action in experience.actions
    }
    source = SourceSystem(application_domain_id=8)
    db = MagicMock()
    for role in PERMISSION_REFERENCE.roles:
        actor = User(id=1, role=role.id if role.scope == "platform" else "guest")
        owns_domain = role.id == "application_domain_owner"
        domain = ApplicationDomain(application_domain_owner_id=1 if owns_domain else 2)
        monkeypatch.setattr(
            access,
            "owner_domain_ids",
            lambda _db, _actor, owns_domain=owns_domain: (
                {7, 8} if owns_domain else set()
            ),
        )
        decisions = {
            "can_create_application_domain": policy.can_create_application_domain(
                actor
            ),
            "can_manage_application_domain": policy.can_manage_application_domain(
                domain, actor
            ),
            "can_transfer_application_domain_ownership": policy.can_transfer_application_domain_ownership(
                actor
            ),
            "can_manage_source_system": access.can_manage_source_system(
                db, actor, source
            ),
            "can_operate_source_system": access.can_operate_source_system(
                db, actor, source
            ),
        }
        for permission, granted in decisions.items():
            assert granted == (role.id in actions[permission].grants)
        if owns_domain:
            assert not policy.can_manage_application_domain(
                ApplicationDomain(application_domain_owner_id=2), actor
            )
            assert not access.can_operate_source_system(
                db, actor, SourceSystem(application_domain_id=None)
            )
