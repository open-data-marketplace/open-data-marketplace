from app.authorization import policy
from app.authorization.permission_reference import PERMISSION_REFERENCE
from app.users.model import User


def test_taxonomy_reference_separates_platform_management_from_tag_assignment() -> None:
    # Scoped catalogue and custody roles help maintain record Tags, while platform
    # administrators own shared definitions and direct confidentiality decisions.
    actions = {
        action.name: action
        for entry in PERMISSION_REFERENCE.experiences
        if entry.label in {"Tags", "Classifications"}
        for action in entry.actions
    }
    for role in PERMISSION_REFERENCE.roles:
        actor = User(role=role.id if role.scope == "platform" else "guest")
        assert (role.id in actions["can_manage_tags"].grants) == policy.can_manage_tags(
            actor
        )
        for name in (
            "can_manage_classification_assignments",
            "can_review_classification_impact",
        ):
            assert (
                role.id in actions[name].grants
            ) == policy.can_manage_classification_assignments(actor)
    assert set(actions["can_assign_tags"].grants) == {
        "admin",
        "data_domain_owner",
        "lead_data_steward",
        "steward",
        "data_custodian",
        "data_engineer",
    }
    assert actions["can_assign_tags"].conditions == {
        "guest": "Use Case domain functional owner",
        "central_data_steward": "Use Case domain functional owner",
    }
