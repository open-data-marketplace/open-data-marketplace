from typing import get_args

from app.authorization.permission_reference import PERMISSION_REFERENCE
from app.authorization.principal import AgentRole
from app.external_agents.permissions import SUPPORTED_PERMISSIONS
from app.external_applications.service import PUBLICATION_PERMISSIONS, SCAN_PERMISSIONS


def test_platform_permission_reference_covers_governance_and_automation() -> None:
    # Administrator operations, scoped Glossary maintenance and token grants use distinct policies.
    experiences = {item.label: item for item in PERMISSION_REFERENCE.experiences}
    for label in (
        "Audit and Monitoring",
        "Platform Administration",
        "External Agents and Applications",
    ):
        assert all(action.grants == ["admin"] for action in experiences[label].actions)

    glossary = {
        action.name: action
        for action in experiences["Glossaries and Collections"].actions
    }
    assert (
        glossary["can_export_glossary_excel"].conditions["guest"] == "Public glossary"
    )
    for name in (
        "can_manage_glossary_relationship_types",
        "can_import_glossary_excel",
        "can_validate_glossary_taxonomy",
        "can_import_glossary_taxonomy",
    ):
        assert set(glossary[name].grants) == {
            "admin",
            "steward",
            "lead_data_steward",
            "data_domain_owner",
        }
        assert not glossary[name].conditions

    automation = experiences["External Agents and Applications"]
    assert automation.agent_roles is not None
    assert {
        role.label.lower().replace(" ", "_") for role in automation.agent_roles
    } == set(get_args(AgentRole))
    assert all(
        grant in SUPPORTED_PERMISSIONS
        for role in automation.agent_roles
        for grant in role.example_grants
    )
    assert automation.application_actions is not None
    grants = {
        action.name: set(action.required_grants)
        for action in automation.application_actions
    }
    assert (
        grants.pop("can_use_application_data_product_publication_api")
        == PUBLICATION_PERMISSIONS
    )
    assert set.union(*grants.values()) == {
        permission
        for permission in SCAN_PERMISSIONS
        if permission.startswith("catalog_scan_")
    }
