"""Verify the DAP technical Asset seed against an isolated PostgreSQL database."""

from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.assets.model import (
    Asset,
    AssetAttributeValue,
    AssetRelationship,
    AssetType,
)
from app.core.database.session import engine
from app.domains.model import Domain
from app.source_systems.filter_group_model import FilterGroup, FilterGroupMember
from app.source_systems.model import SourceSystem
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.seed_application_domains_and_daps import seed as seed_daps
from scripts.seed_dap_technical_assets import (
    SEED_METADATA_KEY,
    SEED_VERSION,
)
from scripts.seed_dap_technical_assets import (
    seed as seed_technical_assets,
)
from scripts.seed_reference_data import seed as seed_reference_data
from tests.scripts.seed_support import seed_policy_administrator

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


@pytest.fixture
def db(mysql_catalogue) -> Generator[Session, None, None]:
    """Keep prerequisites, generated metadata and manual edits inside a rollback."""
    isolated, _config = mysql_catalogue
    with (
        isolated.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
            autoflush=False,
        ) as session,
    ):
        try:
            yield session
        finally:
            transaction.rollback()


def test_seed_builds_hierarchies_attributes_ownership_and_safe_reruns(
    db: Session,
) -> None:
    """Persist all technical objects while preserving manual and unrelated Assets."""
    seed_reference_data(db)
    seed_policy_administrator(db)
    seed_daps(db)
    table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
    assert table_type is not None
    unrelated = Asset(
        name=f"Unrelated manual Asset {uuid4().hex}",
        description="Maintained outside the DAP demo seed.",
        asset_type_id=table_type.id,
    )
    db.add(unrelated)
    db.flush()
    unrelated_values = (unrelated.name, unrelated.description, unrelated.status)

    # Finish fixture setup before the seed opens its own transaction.
    db.commit()
    result = seed_technical_assets(db)
    assert result.assets_created == 1799
    assert result.relationships_created == 1781
    assert len(result.summaries) == 18
    assert sum(item.table_count for item in result.summaries) == 185
    assert sum(item.column_count for item in result.summaries) == 1560
    memberships = list(
        db.execute(
            select(FilterGroupMember.user_id, FilterGroup.name)
            .join(FilterGroup, FilterGroup.id == FilterGroupMember.group_id)
            .where(FilterGroup.deleted_at.is_(None))
        )
    )
    assert any(
        {name for user_id, name in memberships if user_id == identity}
        == {"Banking", "Finance"}
        for identity, _ in memberships
    )

    source_systems = {
        source.code: source
        for source in db.scalars(
            select(SourceSystem).where(
                SourceSystem.code.in_(
                    [item.source_system_code for item in result.summaries]
                )
            )
        )
    }
    all_assets = list(
        db.scalars(
            select(Asset).where(
                Asset.source_system_id.in_(
                    [source.id for source in source_systems.values()]
                )
            )
        )
    )
    seeded_assets = [
        asset
        for asset in all_assets
        if (asset.metadata_json or {}).get(SEED_METADATA_KEY) == SEED_VERSION
        and not (asset.metadata_json or {}).get("unity_domain_demo_retained")
    ]
    assert len(seeded_assets) == 1799
    assets_by_id = {asset.id: asset for asset in seeded_assets}
    tables = [asset for asset in seeded_assets if asset.asset_type.code == "table"]
    columns = [asset for asset in seeded_assets if asset.asset_type.code == "column"]
    assert len(tables) == 185 and len(columns) == 1560

    memberships = {
        (assignment.domain_id, assignment.user_id)
        for assignment in db.scalars(select(UserDomainResponsibility))
    }
    for table in tables:
        assert table.source_system_id is not None
        domain = db.get(Domain, table.effective_domain_id)
        assert domain is not None
        if table.data_owner_id is not None:
            owner = db.get(User, table.data_owner_id)
            assert owner is not None and not owner.is_disabled
            assert (domain.id, owner.id) in memberships
    assert all(item.created_at and item.updated_at for item in seeded_assets)

    relationships = list(
        db.scalars(
            select(AssetRelationship).where(
                AssetRelationship.source_asset_id.in_(assets_by_id),
                AssetRelationship.target_asset_id.in_(assets_by_id),
            )
        )
    )
    assert len(relationships) == 1781
    assert all(
        item.relationship_type is not None and item.relationship_type.code == "contains"
        for item in relationships
    )
    parents = {item.target_asset_id: item.source_asset_id for item in relationships}
    customer_table = next(
        table
        for table in tables
        if table.external_qualified_name
        and "/customer_data/" in table.external_qualified_name
        and table.description is not None
        and table.data_owner_id is not None
    )
    customer_schema = assets_by_id[parents[customer_table.id]]
    customer_catalog = assets_by_id[parents[customer_schema.id]]
    customer_column = next(
        column for column in columns if parents[column.id] == customer_table.id
    )
    assert customer_schema.asset_type.code == "schema"
    assert customer_catalog.asset_type.code == "catalog"
    attribute_values = list(
        db.scalars(
            select(AssetAttributeValue)
            .join(AssetAttributeValue.attribute_type)
            .where(AssetAttributeValue.asset_id == customer_column.id)
        )
    )
    attribute_codes = {value.attribute_type.code for value in attribute_values}
    assert {"data_type", "native_type", "nullable"} <= attribute_codes

    customer_table.description = "Manually curated table description."
    customer_table.data_owner_id = None
    customer_table.data_owner_since = None
    # Preserve the manual edits in the outer fixture transaction before rerunning the seed.
    db.commit()
    second_result = seed_technical_assets(db)
    third_result = seed_technical_assets(db)
    assert second_result.assets_created == third_result.assets_created == 0
    assert (
        second_result.relationships_created == third_result.relationships_created == 0
    )
    db.refresh(customer_table)
    assert customer_table.description == "Manually curated table description."
    assert customer_table.data_owner_id is None
    customer_summary = next(
        item for item in third_result.summaries if item.domain == "Customer"
    )
    assert customer_summary.mismatch_categories["neither_owner_nor_description"] >= 1
    db.refresh(unrelated)
    assert (unrelated.name, unrelated.description, unrelated.status) == unrelated_values

    assert (
        db.scalar(
            select(func.count())
            .select_from(Asset)
            .where(
                Asset.metadata_json["unity_domain_demo_retained"]
                .as_boolean()
                .is_not(True)
            )
            .where(
                Asset.source_system_id.in_(
                    [source.id for source in source_systems.values()]
                )
            )
        )
        == 1799
    )
