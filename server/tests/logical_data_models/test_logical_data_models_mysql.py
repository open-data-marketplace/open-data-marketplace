"""Verify Logical Data Model persistence and mapping integrity on MySQL."""

from collections.abc import Iterator
from typing import Literal
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, configure_mappers

from app.application_domains.model import ApplicationDomain
from app.assets.model import Asset, AssetType
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalDataModelRelationship,
    LogicalDataType,
    LogicalEntity,
    LogicalEntityAssetMapping,
    LogicalRelationship,
)
from app.source_systems.model import SourceSystem
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database",
)


@pytest.fixture
def db(mysql_catalogue) -> Iterator[Session]:
    catalogue, _config = mysql_catalogue
    with Session(catalogue) as session:
        yield session
        session.rollback()


def _model(name: str, code: str | None = None) -> LogicalDataModel:
    suffix = uuid4().hex
    return LogicalDataModel(name=name, code=code or suffix)


def _business_term(
    db: Session,
    kind: Literal["business_object", "business_attribute", "business_term"],
    name: str,
) -> BusinessTerm:
    user = User(
        username=f"ldm-{uuid4().hex}",
        password="unused-test-password",
        email=f"{uuid4().hex}@example.test",
    )
    db.add(user)
    db.flush()
    domain = Domain(
        name=f"Logical model domain {uuid4().hex}",
        description="",
        functional_owner_id=user.id,
    )
    db.add(domain)
    db.flush()
    glossary = Glossary(
        name=f"Logical model glossary {uuid4().hex}",
        description="",
        domain_id=domain.id,
        glossary_owner_id=user.id,
    )
    db.add(glossary)
    db.flush()
    term = BusinessTerm(
        glossary_id=glossary.id,
        business_term_owner_id=user.id,
        kind=kind,
        name=name,
        definition="Logical model mapping test",
        status="draft",
    )
    db.add(term)
    db.flush()
    return term


def test_hierarchy_scoping_types_and_row_version_are_persisted(db: Session) -> None:
    configure_mappers()
    first_model = _model("Customer Model")
    second_model = _model("Policy Model")
    same_name_model = _model("Customer Model")
    first_entity = LogicalEntity(
        logical_data_model=first_model, name="Customer", code="CUSTOMER"
    )
    second_entity = LogicalEntity(
        logical_data_model=first_model, name="Customer History", code="CUSTOMER_HISTORY"
    )
    other_model_entity = LogicalEntity(
        logical_data_model=second_model, name="Customer", code="CUSTOMER"
    )
    first_type = LogicalDataType(
        logical_data_model=first_model,
        name="Identifier",
        code="IDENTIFIER",
        base_data_type="integer",
    )
    other_model_type = LogicalDataType(
        logical_data_model=second_model,
        name="Identifier",
        code="IDENTIFIER",
        base_data_type="integer",
    )
    first_attribute = LogicalAttribute(
        logical_entity=first_entity,
        logical_data_type=first_type,
        name="Customer ID",
        code="CUSTOMER_ID",
        ordinal=0,
        is_primary_identifier=True,
    )
    second_attribute = LogicalAttribute(
        logical_entity=second_entity,
        logical_data_type=first_type,
        name="Previous Customer ID",
        code="CUSTOMER_ID",
        ordinal=0,
    )
    cross_model_type_attribute = LogicalAttribute(
        logical_entity=other_model_entity,
        logical_data_type=first_type,
        name="Cross-model type reference",
        code="CROSS_MODEL_TYPE",
    )
    db.add_all(
        [
            first_model,
            second_model,
            same_name_model,
            first_entity,
            second_entity,
            other_model_entity,
            first_type,
            other_model_type,
            first_attribute,
            second_attribute,
            cross_model_type_attribute,
        ]
    )
    db.flush()

    assert first_entity.logical_data_model_id == first_model.id
    assert first_attribute.logical_entity_id == first_entity.id
    assert first_attribute.logical_data_type_id == first_type.id
    assert first_attribute.logical_data_type is first_type
    assert other_model_entity.code == first_entity.code
    assert other_model_type.code == first_type.code
    assert same_name_model.name == first_model.name
    assert cross_model_type_attribute.logical_data_type_id == first_type.id
    assert first_model.row_version == 1
    assert first_model.version is None


def test_scoped_codes_and_numeric_checks_are_database_enforced(db: Session) -> None:
    model = _model("Scoped model")
    entity = LogicalEntity(logical_data_model=model, name="One", code="ONE")
    other_entity = LogicalEntity(logical_data_model=model, name="Two", code="TWO")
    data_type = LogicalDataType(logical_data_model=model, name="Text", code="TEXT")
    db.add_all([model, entity, other_entity, data_type])
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(_model("Duplicate code", model.code))
        db.flush()
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(LogicalEntity(logical_data_model=model, name="Duplicate", code="ONE"))
        db.flush()
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(LogicalDataType(logical_data_model=model, name="Duplicate", code="TEXT"))
        db.flush()
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            LogicalAttribute(
                logical_entity=entity,
                name="Duplicate",
                code="VALUE",
            )
        )
        db.flush()
        db.add(
            LogicalAttribute(
                logical_entity=entity,
                name="Duplicate again",
                code="VALUE",
            )
        )
        db.flush()
    with (
        pytest.raises(DBAPIError, match="ck_logical_attribute_scale") as failure,
        db.begin_nested(),
    ):
        db.add(
            LogicalAttribute(
                logical_entity=other_entity,
                name="Invalid scale",
                code="INVALID_SCALE",
                precision=3,
                scale=4,
            )
        )
        db.flush()
    assert getattr(failure.value.orig, "sqlstate", None) == "23514"

    db.add(
        LogicalAttribute(
            logical_entity=other_entity,
            name="Scoped value",
            code="VALUE",
        )
    )
    db.flush()


def test_entity_and_model_relationships_are_directed_and_cross_model(
    db: Session,
) -> None:
    first_model = _model("Customer model")
    second_model = _model("Policy model")
    source = LogicalEntity(
        logical_data_model=first_model, name="Customer", code="CUSTOMER"
    )
    target = LogicalEntity(
        logical_data_model=second_model, name="Policy", code="POLICY"
    )
    relationship = LogicalRelationship(
        logical_data_model=first_model,
        source_entity=source,
        target_entity=target,
        name="holds",
        source_cardinality="EXACTLY_ONE",
        target_cardinality="ZERO_OR_MANY",
        status="published",
    )
    model_relationship = LogicalDataModelRelationship(
        source_model=first_model,
        target_model=second_model,
        relationship_type="DEPENDS_ON",
    )
    db.add_all(
        [first_model, second_model, source, target, relationship, model_relationship]
    )
    db.flush()

    assert relationship.source_entity is source
    assert relationship.target_entity is target
    assert relationship.source_cardinality == "EXACTLY_ONE"
    assert relationship.target_cardinality == "ZERO_OR_MANY"
    assert source.outgoing_relationships == [relationship]
    assert target.incoming_relationships == [relationship]
    assert first_model.outgoing_model_relationships == [model_relationship]
    assert second_model.incoming_model_relationships == [model_relationship]
    assert (
        db.scalar(
            select(func.count())
            .select_from(LogicalRelationship)
            .where(LogicalRelationship.logical_data_model_id == first_model.id)
        )
        == 1
    )

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            LogicalRelationship(
                logical_data_model=first_model,
                source_entity=source,
                target_entity=target,
                name="holds",
            )
        )
        db.flush()
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            LogicalDataModelRelationship(
                source_model=first_model,
                target_model=second_model,
                relationship_type="DEPENDS_ON",
            )
        )
        db.flush()
    with (
        pytest.raises(
            DBAPIError, match="ck_logical_data_model_relationship_not_self"
        ) as failure,
        db.begin_nested(),
    ):
        db.add(
            LogicalDataModelRelationship(
                source_model=first_model,
                target_model=first_model,
                relationship_type="RELATED_TO",
            )
        )
        db.flush()
    assert getattr(failure.value.orig, "sqlstate", None) == "23514"


def test_vertical_mappings_preserve_business_and_asset_ownership(db: Session) -> None:
    user = User(
        username=f"ldm-source-{uuid4().hex}",
        password="unused",
        email=f"{uuid4().hex}@example.test",
    )
    db.add(user)
    db.flush()
    application_domain = ApplicationDomain(
        name=f"Logical model application {uuid4().hex}",
        description="",
        application_domain_owner_id=user.id,
    )
    db.add(application_domain)
    db.flush()
    business_object = _business_term(db, "business_object", "Customer")
    second_business_object = _business_term(db, "business_object", "Client")
    business_attribute = _business_term(db, "business_attribute", "Customer ID")
    second_business_attribute = _business_term(db, "business_attribute", "Client ID")
    source_system = SourceSystem(
        code=f"ldm-source-{uuid4().hex}",
        name=f"Logical model source {uuid4().hex}",
        source_type="mysql",
        application_domain=application_domain,
    )
    table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
    column_type = db.scalar(select(AssetType).where(AssetType.code == "column"))
    assert table_type is not None
    assert column_type is not None
    table_asset = Asset(
        asset_type=table_type,
        name="customer",
        source_system=source_system,
    )
    second_table_asset = Asset(
        asset_type=table_type,
        name="customer_archive",
        source_system=source_system,
    )
    column_asset = Asset(
        asset_type=column_type,
        name="customer_id",
        source_system=source_system,
    )
    second_column_asset = Asset(
        asset_type=column_type,
        name="customer_number",
        source_system=source_system,
    )
    model = _model("Customer model")
    entity = LogicalEntity(logical_data_model=model, name="Customer", code="CUSTOMER")
    second_entity = LogicalEntity(
        logical_data_model=model, name="Customer archive", code="CUSTOMER_ARCHIVE"
    )
    attribute = LogicalAttribute(logical_entity=entity, name="ID", code="ID")
    second_attribute = LogicalAttribute(
        logical_entity=entity, name="Number", code="NUMBER"
    )
    entity_mapping = LogicalEntityAssetMapping(
        logical_entity=entity, asset=table_asset, mapping_type="EXACT"
    )
    second_entity_mapping = LogicalEntityAssetMapping(
        logical_entity=entity, asset=second_table_asset, mapping_type="PARTIAL"
    )
    attribute_mapping = LogicalAttributeAssetMapping(
        logical_attribute=attribute, asset=column_asset, mapping_type="EXACT"
    )
    second_attribute_mapping = LogicalAttributeAssetMapping(
        logical_attribute=attribute, asset=second_column_asset, mapping_type="PARTIAL"
    )
    business_object_mappings = [
        BusinessObjectLogicalEntityMapping(
            business_term=business_object,
            logical_entity=entity,
            mapping_type="EXACT",
        )
    ]
    business_object_mappings.extend(
        [
            BusinessObjectLogicalEntityMapping(
                business_term=business_object,
                logical_entity=second_entity,
                mapping_type="PARTIAL",
            ),
            BusinessObjectLogicalEntityMapping(
                business_term=second_business_object,
                logical_entity=entity,
                mapping_type="EXACT",
            ),
        ]
    )
    business_attribute_mappings = [
        BusinessAttributeLogicalAttributeMapping(
            business_term=business_attribute,
            logical_attribute=attribute,
            mapping_type="EXACT",
        )
    ]
    business_attribute_mappings.extend(
        [
            BusinessAttributeLogicalAttributeMapping(
                business_term=business_attribute,
                logical_attribute=second_attribute,
                mapping_type="PARTIAL",
            ),
            BusinessAttributeLogicalAttributeMapping(
                business_term=second_business_attribute,
                logical_attribute=attribute,
                mapping_type="EXACT",
            ),
        ]
    )
    db.add_all(
        [
            source_system,
            table_asset,
            second_table_asset,
            column_asset,
            second_column_asset,
            model,
            entity,
            second_entity,
            attribute,
            second_attribute,
            entity_mapping,
            second_entity_mapping,
            attribute_mapping,
            second_attribute_mapping,
            *business_object_mappings,
            *business_attribute_mappings,
        ]
    )
    db.flush()

    entity_source = entity_mapping.asset.source_system
    attribute_source = attribute_mapping.asset.source_system
    assert entity_source is not None
    assert attribute_source is not None
    assert entity_source.application_domain is not None
    assert attribute_source.application_domain is not None
    assert entity_source.application_domain.id == application_domain.id
    assert attribute_source.application_domain.id == application_domain.id
    assert len(entity.business_object_mappings) == 2
    assert len(attribute.business_attribute_mappings) == 2
    assert all(
        term.kind == "business_object"
        for term in (mapping.business_term for mapping in business_object_mappings)
    )
    assert all(
        term.kind == "business_attribute"
        for term in (mapping.business_term for mapping in business_attribute_mappings)
    )

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            LogicalEntityAssetMapping(
                logical_entity=entity,
                asset=table_asset,
            )
        )
        db.flush()
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            BusinessObjectLogicalEntityMapping(
                business_term=business_object,
                logical_entity=entity,
            )
        )
        db.flush()
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            BusinessAttributeLogicalAttributeMapping(
                business_term=business_attribute,
                logical_attribute=attribute,
            )
        )
        db.flush()
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            LogicalAttributeAssetMapping(
                logical_attribute=attribute,
                asset=column_asset,
            )
        )
        db.flush()
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            LogicalAttributeAssetMapping(
                logical_attribute=attribute,
                asset_id=2147483647,
            )
        )
        db.flush()

    db.delete(entity_mapping)
    db.delete(attribute_mapping)
    db.delete(business_object_mappings[0])
    db.flush()
    assert db.get(Asset, table_asset.id) is table_asset
    assert db.get(Asset, column_asset.id) is column_asset
    assert db.get(Asset, second_table_asset.id) is second_table_asset
    assert db.get(Asset, second_column_asset.id) is second_column_asset
    assert db.get(SourceSystem, source_system.id) is source_system
    assert db.get(ApplicationDomain, application_domain.id) is application_domain
    assert db.get(BusinessTerm, business_object.id) is business_object


def test_business_term_kind_remains_a_service_layer_invariant(db: Session) -> None:
    model = _model("Kind validation model")
    entity = LogicalEntity(logical_data_model=model, name="Thing", code="THING")
    wrongly_typed_term = _business_term(db, "business_term", "General term")
    mapping = BusinessObjectLogicalEntityMapping(
        business_term=wrongly_typed_term,
        logical_entity=entity,
    )
    db.add_all([model, entity, mapping])
    db.flush()

    # The FK guarantees the BusinessTerm exists; a future service must enforce its kind.
    assert mapping.business_term.kind == "business_term"
