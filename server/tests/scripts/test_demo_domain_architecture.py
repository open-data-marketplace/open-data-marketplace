"""Check that curated demo meanings are grounded in scoped operational structures."""

from collections import Counter

from scripts.demo_architecture_coverage import _percent
from scripts.reference_business_layer import MODELS as BUSINESS_MODELS
from scripts.reference_business_rules import PORTFOLIOS
from scripts.reference_catalog import COUNTRIES
from scripts.reference_domain_architecture import OBJECT_BLUEPRINTS, SOURCE_CODES
from scripts.reference_domain_data_products import PRODUCT_USE_CASES, PRODUCTS
from scripts.reference_logical_data_models import (
    LOGICAL_RELATIONSHIPS,
    MODELS,
    PHYSICAL_ENTITY_MAPPINGS,
    validate_definitions,
)
from scripts.reference_use_cases import USE_CASES
from scripts.seed_dap_technical_assets import (
    DOMAIN_ASSETS,
    _column_description_indices,
    _columns_for_table,
    _logical_type,
    _table_columns,
)


def test_operational_blueprints_replace_projection_placeholders():
    # Coverage must come from actual operational subjects, without shrinking the Business layer population.
    validate_definitions()
    assert set(SOURCE_CODES) == {model.domain_key for model in BUSINESS_MODELS}
    assert len(MODELS) == 10
    assert not any("PROJECTION" in model.code for model in MODELS)
    assert not any(
        table.name.startswith("business_projection_")
        for domain in DOMAIN_ASSETS
        for table in domain.tables
    )
    for model in BUSINESS_MODELS:
        blueprints = [b for b in OBJECT_BLUEPRINTS if b.domain_key == model.domain_key]
        assert {b.object_key for b in blueprints} == {o.key for o in model.objects}
        assert {a.business_key for b in blueprints for a in b.attributes} == {
            a.key for a in model.attributes
        }
        assert len(model.attributes) == 18
        assert not any(
            a.key.endswith(("_source_reference", "_record_effective_from"))
            for a in model.attributes
        )


def test_every_logical_field_has_a_scoped_compatible_physical_implementation():
    # Dates, amounts, identifiers and booleans retain credible types at the correct Entity and table levels.
    models = {model.code: model for model in MODELS}
    logical = {
        (model.code, entity.code, attribute.code): attribute
        for model in MODELS
        for entity in model.entities
        for attribute in entity.attributes
    }
    represented = set()
    represented_entities = set()
    # The shared Unity source can repeat a table name in different domain catalogs.
    domains = {domain.domain_key: domain for domain in DOMAIN_ASSETS}
    implementation_keys = [
        (p.model_code, p.entity_code, p.domain_key, p.table_name)
        for p in PHYSICAL_ENTITY_MAPPINGS
    ]
    assert len(implementation_keys) == len(set(implementation_keys))
    for mapping in PHYSICAL_ENTITY_MAPPINGS:
        domain = domains[mapping.domain_key]
        assert SOURCE_CODES[domain.domain_key] == mapping.source_system_code
        table = next(t for t in domain.tables if t.name == mapping.table_name)
        columns = {
            c.name: c for c in _columns_for_table(table, domain.tables.index(table))
        }
        types = {t.code: t for t in models[mapping.model_code].types}
        represented_entities.add((mapping.model_code, mapping.entity_code))
        pairs = [
            (field.logical_attribute_code, field.physical_attribute_name)
            for field in mapping.attributes
        ]
        assert len(pairs) == len(set(pairs))
        # One operational value has one meaning within an Entity, rather than duplicated logical aliases.
        columns_in_scope = [
            field.physical_attribute_name for field in mapping.attributes
        ]
        assert len(columns_in_scope) == len(set(columns_in_scope))
        for field in mapping.attributes:
            key = mapping.model_code, mapping.entity_code, field.logical_attribute_code
            physical_type = _logical_type(
                columns[field.physical_attribute_name].native_type
            )[0]
            assert types[logical[key].type_code].base_data_type == physical_type, key
            represented.add(key)
    assert represented == set(logical)
    assert represented_entities == {
        (model.code, entity.code) for model in MODELS for entity in model.entities
    }


def test_business_rules_and_reference_key_relationships_remain_valid():
    # Existing governed requirements keep their meanings and all new relationships name real contextual keys.
    entities = {
        (model.code, entity.code): entity
        for model in MODELS
        for entity in model.entities
    }
    attributes = {
        (model.code, entity.code, attribute.code): attribute
        for model in MODELS
        for entity in model.entities
        for attribute in entity.attributes
    }
    for rules in PORTFOLIOS.values():
        for rule in rules:
            assert set(rule.entities) <= entities.keys()
            assert set(rule.attributes) <= attributes.keys()
    references = [
        relation
        for relation in LOGICAL_RELATIONSHIPS
        if relation.source_attribute_code is not None
    ]
    assert len(references) == 20
    for relation in references:
        assert (
            relation.model_code,
            relation.source_entity_code,
            relation.source_attribute_code,
        ) in attributes
        assert (
            relation.target_model_code,
            relation.target_entity_code,
            relation.target_attribute_code,
        ) in attributes
        assert relation.source_cardinality == "ZERO_OR_MANY"
        assert relation.target_cardinality == "ZERO_OR_ONE"
        assert not relation.is_identifying


def test_every_operational_product_has_meaningful_same_domain_consumption():
    # The Product backbone must reach registered Use Cases rather than stopping at unused Product records.
    assert set(PRODUCT_USE_CASES) == {product.key for product in PRODUCTS}
    for product in PRODUCTS:
        names = PRODUCT_USE_CASES[product.key]
        assert names
        assert len(names) == len(set(names))
        assert set(names) <= {case.name for case in USE_CASES[product.domain_key]}
        assert set(product.technical_tables) <= {
            t.name
            for d in DOMAIN_ASSETS
            if d.domain_key == product.domain_key
            for t in d.tables
        }
    assert set(Counter(b.mapping_type for b in OBJECT_BLUEPRINTS)) >= {
        "EXACT",
        "PARTIAL",
        "SPECIALIZATION",
    }


def test_empty_coverage_is_not_reported_as_perfect():
    # Domains with no applicable business population show N/A rather than fabricated one-hundred-percent coverage.
    assert _percent(0, 0) is None
    assert _percent(6, 8) == 75
    assert _percent(18, 18) == 100


def test_country_portfolios_are_small_shared_and_english_first():
    # Each country implements shared concepts through its own complete, bounded physical portfolio.
    for country in COUNTRIES:
        domain = next(d for d in DOMAIN_ASSETS if d.domain_key == country.key)
        assert domain.catalog_name.startswith(f"{country.key}_")
        assert len(domain.tables) == 10
        assert (
            sum(len(_columns_for_table(t, i)) for i, t in enumerate(domain.tables))
            == 80
        )
        models = {
            b.model_code for b in OBJECT_BLUEPRINTS if b.domain_key == country.key
        }
        assert models <= {
            "CUSTOMER_PARTY_LDM",
            "POLICY_CONTRACT_LDM",
            "CLAIMS_LDM",
            "FINANCE_ACCOUNTING_LDM",
        }
        described = _column_description_indices(domain, 80)
        offset = 0
        local = []
        for index, table in enumerate(domain.tables):
            columns = _table_columns(country.name, table, index, described, offset)
            for _column, description, _position in columns:
                if description and "Local definition (" in description:
                    english, translated = description.split("\n", 1)
                    assert f"the {country.name} Data Domain" in english
                    assert translated.startswith(
                        f"Local definition ({country.language}): "
                    )
                    assert country.local_definition in translated
                    local.append(description)
            offset += len(columns)
        assert 0.20 <= len(local) / 80 <= 0.35
