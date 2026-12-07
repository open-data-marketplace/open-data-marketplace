from unittest.mock import MagicMock

import pytest

from app.assets.model import Asset
from app.authorization.permission_reference import PERMISSION_REFERENCE
from app.data_quality import service
from app.external_applications.service import SCAN_PERMISSIONS
from app.users.model import User


def test_quality_matrix_matches_check_custody_and_domain_maintenance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Each scoped role contributes its own check authority for this Asset.
    section = next(
        entry
        for entry in PERMISSION_REFERENCE.experiences
        if entry.label == "Data Quality"
    )
    actions = {action.name: action for action in section.actions}
    names = (
        "can_create_data_quality_check",
        "can_manage_data_quality_check",
        "can_delete_data_quality_check",
    )
    db = MagicMock()
    asset = Asset(data_domain_id=7)
    for role in PERMISSION_REFERENCE.roles:
        user = User(role=role.id if role.scope == "platform" else "guest")
        monkeypatch.setattr(
            service,
            "can_manage_data_asset",
            lambda *_, current=role.id: (
                current in {"admin", "data_custodian", "data_engineer"}
            ),
        )
        monkeypatch.setattr(
            service.policy,
            "can_manage_catalog_domain",
            lambda _db, _actor, domain_id, current=role.id: (
                domain_id == 7
                and current in {"steward", "lead_data_steward", "data_domain_owner"}
            ),
        )
        allowed = service.can_manage_data_quality_check(db, user, asset)
        assert all(allowed == (role.id in actions[name].grants) for name in names)
    assert actions["can_ingest_data_quality_execution"].grants == ["admin"]
    assert actions["can_reconcile_soda_data_quality_checks"].grants == ["admin"]


def test_quality_reference_lists_each_configurable_application_grant() -> None:
    # Token requirements come from the application API, independently of personal roles.
    section = next(
        entry
        for entry in PERMISSION_REFERENCE.experiences
        if entry.label == "Data Quality"
    )
    assert section.application_actions is not None
    grants = [
        grant
        for action in section.application_actions
        for grant in action.required_grants
    ]
    assert len(grants) == len(set(grants))
    assert set(grants) == {
        permission
        for permission in SCAN_PERMISSIONS
        if permission.startswith("data_quality_")
    }
