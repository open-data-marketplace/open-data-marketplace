from scripts.reference_logical_data_models import (
    LOGICAL_RELATIONSHIPS,
    MODEL_RELATIONSHIPS,
    MODELS,
    PHYSICAL_ENTITY_MAPPINGS,
    validate_definitions,
)


def test_logical_demo_definitions_meet_portfolio_size_and_type_requirements() -> None:
    # Keep the published demo portfolio substantial, internally typed and reproducible.
    validate_definitions()
    assert [model.code for model in MODELS[:4]] == [
        "CUSTOMER_PARTY_LDM",
        "POLICY_CONTRACT_LDM",
        "CLAIMS_LDM",
        "FINANCE_ACCOUNTING_LDM",
    ]
    assert [model.name for model in MODELS[:4]] == [
        "Customer & Party Logical Data Model",
        "Policy & Insurance Contract Logical Data Model",
        "Claims Logical Data Model",
        "Finance & Accounting Logical Data Model",
    ]
    for model in MODELS:
        assert len(model.entities) >= 2
        type_codes = {item.code for item in model.types}
        assert type_codes
        assert len(type_codes) == len(model.types)
        assert len({item.code for item in model.entities}) == len(model.entities)
        for entity in model.entities:
            assert len(entity.attributes) >= 2
            assert len({item.code for item in entity.attributes}) == len(
                entity.attributes
            )
            assert all(item.type_code in type_codes for item in entity.attributes)


def test_logical_demo_relationships_and_physical_candidates_resolve() -> None:
    # Relationship owners follow their source entity; mappings name declared concepts.
    models = {model.code: model for model in MODELS}
    for relationship in LOGICAL_RELATIONSHIPS:
        owner = models[relationship.model_code]
        source = {item.code for item in owner.entities}
        target = {item.code for item in models[relationship.target_model_code].entities}
        assert relationship.source_entity_code in source
        assert relationship.target_entity_code in target
    for relationship in MODEL_RELATIONSHIPS:
        assert relationship.source_model_code in models
        assert relationship.target_model_code in models
    for mapping in PHYSICAL_ENTITY_MAPPINGS:
        model = models[mapping.model_code]
        entity = next(
            item for item in model.entities if item.code == mapping.entity_code
        )
        attribute_codes = {item.code for item in entity.attributes}
        assert all(
            item.logical_attribute_code in attribute_codes
            for item in mapping.attributes
        )
