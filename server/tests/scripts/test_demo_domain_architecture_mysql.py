"""Validate the fully seeded marketplace_test catalogue without resetting another database."""

import os
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.business_terms import service as term_service
from app.business_terms.schemas import BusinessTermCreate
from app.core.database import model_registry as m
from app.core.database.session import engine
from scripts.demo_architecture_coverage import (
    calculate_domain_coverage,
    validate_domain_coverage,
)
from scripts.reference_domain_data_products import PRODUCT_USE_CASES, PRODUCTS
from scripts.seed_reference_data import DOMAINS

pytestmark = pytest.mark.skipif(
    engine.url.database != "marketplace_test"
    or os.environ.get("RUN_DEMO_ARCHITECTURE_TESTS") != "1",
    reason="requires the complete marketplace_test seed and explicit RUN_DEMO_ARCHITECTURE_TESTS=1",
)


@pytest.fixture
def db():
    # Every negative scenario rolls back its own records and retains the complete acceptance catalogue.
    with engine.connect() as connection, connection.begin() as transaction:
        with Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as session:
            yield session
        transaction.rollback()


def test_all_domains_meet_each_coverage_target_and_have_real_consumption(db):
    # Separate Object, Attribute, physical and complete-chain measures must each meet the requested minimum.
    reports = calculate_domain_coverage(db)
    assert len(reports) == len(DOMAINS)
    validate_domain_coverage(reports)
    for report in reports:
        assert (
            report.objects.total
            == report.objects.mapped
            == report.objects.complete
            == 6
        ), report
        assert (
            report.attributes.total
            == report.attributes.mapped
            == report.attributes.complete
            == 18
        ), report
        assert (
            report.logical_entity_physical_percent
            == report.logical_attribute_physical_percent
            == 100
        ), report
        assert report.entity_implementations_in_products_percent == 100, report
        assert report.consumed_product_percent == 100, report
        assert report.columns_with_consumed_parent_context == report.physical_columns, (
            report
        )
        assert not report.violations, report
    for definition in PRODUCTS:
        product = db.scalars(
            select(m.DataProduct).where(m.DataProduct.name == definition.name)
        ).one()
        cases = set(
            db.scalars(
                select(m.UseCase.name)
                .join(
                    m.DataProductUseCase,
                    m.DataProductUseCase.use_case_id == m.UseCase.id,
                )
                .where(m.DataProductUseCase.data_product_id == product.id)
            )
        )
        assert set(PRODUCT_USE_CASES[definition.key]) <= cases


@pytest.mark.parametrize(
    "kind,added,total,percent",
    [
        ("business_object", 2, 8, 75),
        ("business_attribute", 5, 23, 78.26),
    ],
)
def test_denominator_includes_nonseed_published_meanings(
    db, kind, added, total, percent
):
    # Additional governed meanings lower coverage; a blueprint-only denominator would hide the missing concepts.
    collection = db.scalars(
        select(m.Glossary)
        .join(m.Domain, m.Domain.id == m.Glossary.domain_id)
        .where(m.Domain.name == "Customer", m.Glossary.is_collection.is_(True))
    ).one()
    admin = db.scalars(select(m.User).where(m.User.username == "john.doe")).one()
    names = [f"Unmapped test business meaning {uuid4().hex}" for _ in range(added)]
    for name in names:
        term_service.create_term(
            db,
            BusinessTermCreate(
                name=name,
                definition="A separately governed business concept without a proposed logical representation.",
                kind=kind,
                glossary_id=collection.id,
                business_term_owner_id=admin.id,
                status="published",
            ),
            admin,
        )
    reports = calculate_domain_coverage(db)
    customer = next(report for report in reports if report.domain_key == "customer")
    measure = customer.objects if kind == "business_object" else customer.attributes
    assert measure.total == total
    assert measure.logical_percent == measure.complete_percent == percent
    with pytest.raises(RuntimeError) as error:
        validate_domain_coverage(reports)
    assert all(name in str(error.value) for name in names)


def test_retired_mapping_does_not_count_and_current_denominator_is_retained(db):
    # Historical mapping rows cannot inflate the logical coverage numerator.
    links = list(
        db.scalars(
            select(m.BusinessObjectLogicalEntityMapping)
            .join(
                m.BusinessTerm,
                m.BusinessTerm.id
                == m.BusinessObjectLogicalEntityMapping.business_term_id,
            )
            .join(m.Glossary, m.Glossary.id == m.BusinessTerm.glossary_id)
            .join(m.Domain, m.Domain.id == m.Glossary.domain_id)
            .where(m.Domain.name == "Customer")
            .limit(2)
        )
    )
    assert len(links) == 2
    for link in links:
        link.status = "retired"
    db.flush()
    customer = next(
        report
        for report in calculate_domain_coverage(db)
        if report.domain_key == "customer"
    )
    assert (
        customer.objects.total == 6
        and customer.objects.mapped == customer.objects.complete == 4
    )
    assert not customer.meets_threshold


def test_wrong_physical_semantic_level_is_reported(db):
    # Valid foreign keys do not make a table a valid implementation of a Logical Attribute.
    link = db.scalars(select(m.LogicalAttributeAssetMapping)).first()
    assert link is not None
    table = db.scalars(
        select(m.LogicalEntityAssetMapping)
        .join(
            m.LogicalAttribute,
            m.LogicalAttribute.logical_entity_id
            == m.LogicalEntityAssetMapping.logical_entity_id,
        )
        .where(m.LogicalAttribute.id == link.logical_attribute_id)
    ).first()
    assert table is not None
    link.asset_id = table.asset_id
    db.flush()
    reports = calculate_domain_coverage(db)
    assert any(
        "Wrong Attribute implementation Asset type" in issue
        for report in reports
        for issue in report.violations
    )
    with pytest.raises(RuntimeError):
        validate_domain_coverage(reports)


@pytest.mark.parametrize(
    "field,value", [("archived", True), ("current", False), ("status", "draft")]
)
def test_ineligible_business_concepts_do_not_inflate_denominators(db, field, value):
    # Browse-ineligible records are excluded explicitly, independently of how many mapping rows remain.
    term = db.scalars(
        select(m.BusinessTerm).where(
            m.BusinessTerm.kind == "business_attribute",
            m.BusinessTerm.current.is_(True),
        )
    ).first()
    assert term is not None
    before = calculate_domain_coverage(db)
    setattr(term, field, value)
    db.flush()
    after = calculate_domain_coverage(db)
    assert (
        sum(report.attributes.total for report in after)
        == sum(report.attributes.total for report in before) - 1
    )


def test_logical_ownership_and_reference_relationships_are_persisted(db):
    # Model ownership, contextual endpoint pairs and typed references must survive real MySQL persistence.
    entities = {entity.id: entity for entity in db.scalars(select(m.LogicalEntity))}
    attributes = {
        attribute.id: attribute for attribute in db.scalars(select(m.LogicalAttribute))
    }
    types = {
        data_type.id: data_type for data_type in db.scalars(select(m.LogicalDataType))
    }
    assert len(entities) == 76 and len(attributes) == 363
    for attribute in attributes.values():
        assert attribute.logical_entity_id in entities
        assert attribute.logical_data_type_id in types
        assert (
            types[attribute.logical_data_type_id].logical_data_model_id
            == entities[attribute.logical_entity_id].logical_data_model_id
        )
    relationships = {r.id: r for r in db.scalars(select(m.LogicalRelationship))}
    for relationship in relationships.values():
        assert (
            entities[relationship.source_entity_id].logical_data_model_id
            == relationship.logical_data_model_id
        )
        assert relationship.target_entity_id in entities
    pairs = list(db.scalars(select(m.LogicalRelationshipAttributePair)))
    assert len(pairs) == 20
    for pair in pairs:
        relationship = relationships[pair.relationship_id]
        assert (
            pair.source_entity_id
            == relationship.source_entity_id
            == attributes[pair.source_attribute_id].logical_entity_id
        )
        assert (
            pair.target_entity_id
            == relationship.target_entity_id
            == attributes[pair.target_attribute_id].logical_entity_id
        )
        assert relationship.source_cardinality == "ZERO_OR_MANY"
        assert relationship.target_cardinality == "ZERO_OR_ONE"


def test_all_product_assets_and_business_terms_respect_product_domain(db):
    # Every Product output and governed term must belong to the Product's actual Data Domain.
    products = {product.id: product for product in db.scalars(select(m.DataProduct))}
    sources = {source.id: source for source in db.scalars(select(m.SourceSystem))}
    assets = {asset.id: asset for asset in db.scalars(select(m.Asset))}
    terms = {term.id: term for term in db.scalars(select(m.BusinessTerm))}
    glossaries = {glossary.id: glossary for glossary in db.scalars(select(m.Glossary))}
    for membership in db.scalars(select(m.DataProductAsset)):
        asset = assets[membership.asset_id]
        assert asset.source_system_id in sources
        assert (
            asset.effective_domain_id == products[membership.data_product_id].domain_id
        )
    for membership in db.scalars(select(m.DataProductBusinessTerm)):
        glossary = glossaries[terms[membership.business_term_id].glossary_id]
        assert glossary.domain_id == products[membership.data_product_id].domain_id
