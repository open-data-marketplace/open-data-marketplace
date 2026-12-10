import re
from typing import get_args

from app.application_domains.responsibility import TechnicalResponsibilityRole
from app.authorization.permission_reference import PERMISSION_REFERENCE
from app.external_applications.service import PUBLICATION_PERMISSIONS, SCAN_PERMISSIONS
from app.users.domain_responsibility import ROLE_LABELS
from app.users.roles import PLATFORM_ROLE_LABELS


def test_application_reference_does_not_require_product_grants_for_manual_assets():
    # Source-specific maintenance must remain available to an independently authorized application.
    actions = {
        action.name: action
        for item in PERMISSION_REFERENCE.experiences
        for action in item.application_actions or []
    }
    assert actions["can_maintain_manual_assets_as_application"].required_grants == [
        "manual_asset_maintenance:{source_id}"
    ]
    assert (
        "not an authentication prerequisite"
        in actions["can_use_application_data_product_publication_api"].context
    )


def test_permission_reference_inventory_matches_persisted_roles_and_application_grants():
    # Keep every assignable human responsibility and application grant visible in the reference.
    reference = PERMISSION_REFERENCE
    assert {role.id for role in reference.roles} == (
        set(PLATFORM_ROLE_LABELS)
        | set(ROLE_LABELS)
        | set(get_args(TechnicalResponsibilityRole))
    )
    actions = [action for item in reference.experiences for action in item.actions]
    application_actions = [
        action
        for item in reference.experiences
        for action in item.application_actions or ()
    ]
    names = [action.name for action in [*actions, *application_actions]]
    assert len(set(names)) == len(names)
    assert all(
        re.fullmatch(r"can_[a-z][a-z0-9]*(?:_[a-z0-9]+)*", name) for name in names
    )
    assert all(set(action.grants).isdisjoint(action.conditions) for action in actions)
    seen_grants = {
        grant for action in application_actions for grant in action.required_grants
    }
    assert seen_grants == (
        PUBLICATION_PERMISSIONS
        | SCAN_PERMISSIONS
        | {"manual_asset_maintenance:{source_id}"}
    )


def test_permission_reference_keeps_activity_and_asset_ownership_scoped() -> None:
    # Being an activity author, a Manual Source maintainer or a CDE reader confers distinct rights.
    actions = {
        action.name: action
        for item in PERMISSION_REFERENCE.experiences
        for action in item.actions
    }
    assert (
        actions["can_manage_marketplace_activity"].conditions["guest"] == "Own activity"
    )
    assert (
        actions["can_edit_own_catalogue_comment"].conditions["admin"]
        == "Comment author"
    )
    assert set(actions["can_manage_manual_assets"].grants) == {
        "admin",
        "data_custodian",
        "data_engineer",
    }
    assert actions["can_manage_manual_asset_application_grants"].grants == ["admin"]
    assert (
        actions["can_read_critical_data_element"].conditions["guest"]
        == "Public glossary"
    )
