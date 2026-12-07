"""Verify additive Logical Data Model demo seeding on isolated PostgreSQL."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.assets.default_metamodel import CONTAINS_CODE, seed_default_metamodel
from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.core.database.session import engine
from app.logical_data_models.model import (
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
from scripts.reference_logical_data_models import LOGICAL_RELATIONSHIPS, MODELS
from scripts.reference_unity_domain_catalogs import SOURCE_CODE, SOURCE_NAME
from scripts.seed_dap_technical_assets import DOMAIN_ASSETS, _qualified_name
from scripts.seed_logical_data_models import EXTERNAL_SOURCE, seed

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database",
)


def _create_mapping_prerequisites(catalogue: Engine) -> None:
    # Provide selected DAP Assets so the seed proves mapping without creating technical Assets.
    with Session(catalogue) as db, db.begin():
        seed_default_metamodel(db.connection())
        source = SourceSystem(code=SOURCE_CODE, name=SOURCE_NAME, source_type="mysql")
        table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        column_type = db.scalar(select(AssetType).where(AssetType.code == "column"))
        contains = db.scalar(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == CONTAINS_CODE
            )
        )
        assert table_type is not None
        assert column_type is not None
        assert contains is not None
        db.add(source)
        db.flush()
        # Mapping looks up the table by its full catalog and Schema identity on the shared source.
        customer = next(item for item in DOMAIN_ASSETS if item.domain_key == "customer")
        definition = next(
            item for item in customer.tables if item.name == "customer_profile"
        )
        table = Asset(
            source_system_id=source.id,
            asset_type_id=table_type.id,
            name="customer_profile",
            external_qualified_name=_qualified_name(
                source.code,
                customer.catalog_name,
                customer.schemas[definition.schema_index],
                definition.name,
            ),
            origin="manual",
        )
        status_column = Asset(
            source_system_id=source.id,
            asset_type_id=column_type.id,
            name="party_status",
            origin="manual",
        )
        country_column = Asset(
            source_system_id=source.id,
            asset_type_id=column_type.id,
            name="country_code",
            origin="manual",
        )
        db.add_all([table, status_column, country_column])
        db.flush()
        db.add_all(
            [
                AssetRelationship(
                    relationship_type_id=contains.id,
                    source_asset_id=table.id,
                    target_asset_id=column.id,
                )
                for column in (status_column, country_column)
            ]
        )
        db.add(
            LogicalDataModel(
                code="UNRELATED_TEST_MODEL",
                name="Unrelated test model",
            )
        )


def test_logical_demo_seed_is_additive_and_idempotent(mysql_catalogue) -> None:
    # Repeated runs preserve unrelated catalogue records and produce the same owned graph.
    catalogue, _config = mysql_catalogue
    _create_mapping_prerequisites(catalogue)

    with Session(catalogue) as db:
        first = seed(db)
        second = seed(db)

        assert len(first.model_counts) == 10
        assert sum(item.entities for item in first.model_counts) >= 32
        assert sum(item.attributes for item in first.model_counts) >= 192
        assert first.models_created == 10
        assert first.entities_created == sum(len(model.entities) for model in MODELS)
        assert first.attributes_created == sum(
            len(entity.attributes) for model in MODELS for entity in model.entities
        )
        assert first.entity_mappings_created == 3
        assert first.attribute_mappings_created == 4
        assert first.physical_mappings_unavailable > 0

        for name in (
            "models_created",
            "data_types_created",
            "entities_created",
            "attributes_created",
            "logical_relationships_created",
            "model_relationships_created",
            "entity_mappings_created",
            "attribute_mappings_created",
        ):
            assert getattr(second, name) == 0
        assert (
            second.physical_mappings_unavailable == first.physical_mappings_unavailable
        )
        assert second.model_counts == first.model_counts

        assert (
            db.scalar(
                select(func.count(LogicalDataModel.id)).where(
                    LogicalDataModel.external_source == EXTERNAL_SOURCE
                )
            )
            == 10
        )
        assert (
            db.scalar(
                select(func.count(LogicalDataModel.id)).where(
                    LogicalDataModel.code == "UNRELATED_TEST_MODEL"
                )
            )
            == 1
        )
        assert db.scalar(select(func.count(LogicalEntity.id))) == sum(
            len(model.entities) for model in MODELS
        )
        assert db.scalar(select(func.count(LogicalDataType.id))) == sum(
            len(model.types) for model in MODELS
        )
        assert db.scalar(select(func.count(LogicalRelationship.id))) == len(
            LOGICAL_RELATIONSHIPS
        )
        assert db.scalar(select(func.count(LogicalDataModelRelationship.id))) == 7
        assert db.scalar(select(func.count(LogicalEntityAssetMapping.id))) == 3
        entity_mappings = db.execute(
            select(LogicalEntity.code, Asset.name)
            .join(
                LogicalEntityAssetMapping,
                LogicalEntityAssetMapping.logical_entity_id == LogicalEntity.id,
            )
            .join(Asset, Asset.id == LogicalEntityAssetMapping.asset_id)
        ).all()
        assert {tuple(row) for row in entity_mappings} == {
            (code, "customer_profile")
            for code in ("CUSTOMER", "PARTY", "NATURAL_PERSON")
        }
        assert db.scalar(select(func.count(LogicalAttributeAssetMapping.id))) == 4
        attribute_mappings = set(
            db.execute(
                select(LogicalAttribute.code, Asset.name)
                .join(
                    LogicalAttributeAssetMapping,
                    LogicalAttributeAssetMapping.logical_attribute_id
                    == LogicalAttribute.id,
                )
                .join(Asset, Asset.id == LogicalAttributeAssetMapping.asset_id)
            ).all()
        )
        assert attribute_mappings == {
            ("CUSTOMER_STATUS_CODE", "party_status"),
            ("SERVICING_COUNTRY_CODE", "country_code"),
            ("PARTY_STATUS_CODE", "party_status"),
            ("COUNTRY_CODE", "country_code"),
        }

        bad_type_ownership = db.scalar(
            select(func.count(LogicalAttribute.id))
            .join(
                LogicalEntity,
                LogicalEntity.id == LogicalAttribute.logical_entity_id,
            )
            .join(
                LogicalDataType,
                LogicalDataType.id == LogicalAttribute.logical_data_type_id,
            )
            .where(
                LogicalEntity.logical_data_model_id
                != LogicalDataType.logical_data_model_id
            )
        )
        assert bad_type_ownership == 0
        assert (
            db.scalar(
                select(func.count(LogicalEntityAssetMapping.id)).where(
                    LogicalEntityAssetMapping.status == "active"
                )
            )
            == 3
        )
