from app.authorization.permission_reference import PERMISSION_REFERENCE


def test_lineage_and_linkage_reference_distinguishes_the_editor_and_both_endpoints():
    # The same link has different authority depending on where the editor is opened.
    section = next(
        entry
        for entry in PERMISSION_REFERENCE.experiences
        if entry.label == "Lineage and Linkage"
    )
    actions = {action.name: action for action in section.actions}
    term_asset = actions["can_manage_business_term_asset_mappings"]
    assert term_asset.grants == ["admin"]
    assert term_asset.conditions == {
        "steward": "With Asset custody",
        "lead_data_steward": "With Asset custody",
        "data_domain_owner": "With Asset custody",
        "data_custodian": "With Term governance",
        "data_engineer": "With Term governance",
    }
    assert set(actions["can_manage_business_concept_logical_mappings"].grants) == {
        "admin",
        "steward",
        "lead_data_steward",
        "data_domain_owner",
    }
    assert set(actions["can_manage_logical_to_asset_mappings"].grants) == {
        "admin",
        "steward",
        "lead_data_steward",
        "data_domain_owner",
        "application_domain_owner",
        "data_custodian",
    }
    assert set(actions["can_manage_data_asset_logical_mappings"].grants) == {
        "admin",
        "data_custodian",
        "data_engineer",
    }
