"""Persist demo lineage in rollback-isolated PostgreSQL, never the development database."""

from collections.abc import Generator

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.assets.default_metamodel import DATA_FLOW_CODE
from app.assets.model import (
    Asset,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.core.database.session import engine
from app.source_systems.model import SourceSystem
from scripts.seed_unity_catalog_demo import SOURCE_CODE
from scripts.seed_unity_catalog_demo import seed as seed_metadata
from scripts.seed_unity_catalog_demo_lineage import (
    MAPPINGS,
    column_qualified_name,
    seed,
)

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


@pytest.fixture
def db(mysql_catalogue) -> Generator[Session, None, None]:
    """Keep every test's metadata and lineage inside a rolled-back outer transaction."""
    engine, _ = mysql_catalogue
    with (
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
            autoflush=False,
        ) as session,
    ):
        try:
            # Lineage seed assertions inspect retained storage, independently of catalogue eligibility.
            from scripts.seed_dap_technical_assets import retained_inventory

            with retained_inventory(session):
                yield session
        finally:
            transaction.rollback()


def _relationships(db: Session) -> dict[tuple[int, int, int], int]:
    """Snapshot relationship identities and IDs to detect duplicate or changed edges."""
    return {
        (edge.relationship_type_id, edge.source_asset_id, edge.target_asset_id): edge.id
        for edge in db.scalars(select(AssetRelationship))
    }


def test_seed_reuses_assets_and_persists_idempotent_column_data_flow(
    db: Session,
) -> None:
    metadata_result = seed_metadata(db)
    assert metadata_result.assets == 353
    with db.begin():
        assets = list(db.scalars(select(Asset).order_by(Asset.id)))
        # Include timestamps and metadata: lineage must not modify existing assets.
        snapshot = [
            (asset.id, asset.external_id, asset.updated_at, asset.metadata_json)
            for asset in assets
        ]
        source_count = db.scalar(select(func.count()).select_from(SourceSystem))
        type_count = db.scalar(select(func.count()).select_from(AssetRelationshipType))
        original_edges = _relationships(db)
        ids = {asset.external_qualified_name: asset.id for asset in assets}
        data_flow = db.scalars(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == DATA_FLOW_CODE
            )
        ).one()
        flow_id = data_flow.id

    first = seed(db)
    expected = {
        (
            flow_id,
            ids[column_qualified_name(path)],
            ids[column_qualified_name(mapping.target)],
        )
        for mapping in MAPPINGS
        for path in mapping.sources
    }
    assert first.relationships == len(expected)
    assert first.existing_relationships == 0
    with db.begin():
        after = _relationships(db)
        assert after.keys() - original_edges.keys() == expected
        assert all(
            after[identity] == edge_id for identity, edge_id in original_edges.items()
        )
        flows = list(
            db.scalars(
                select(AssetRelationship).where(
                    AssetRelationship.relationship_type_id == flow_id
                )
            )
        )
        assert len(flows) == len(expected)
        for edge in flows:
            assert edge.source_asset.asset_type.code == "column"
            assert edge.target_asset.asset_type.code == "column"
            assert (
                edge.source_asset.source_system_id == edge.target_asset.source_system_id
            )
            source_name = edge.source_asset.external_qualified_name
            target_name = edge.target_asset.external_qualified_name
            assert source_name is not None and target_name is not None
            assert (source_name.split("/")[-3], target_name.split("/")[-3]) in {
                ("bronze_crm", "silver_crm"),
                ("silver_crm", "gold_marketing"),
            }
            assert edge.metadata_json is not None
            assert edge.metadata_json["source"] == "unity_catalog_demo"
            assert edge.metadata_json["mapping_kind"] in {
                "direct",
                "renamed",
                "derived",
                "aggregated",
            }

        # Assert actual persisted paths, not only the declarative mapping definitions.
        def has_edge(upstream: str, downstream: str) -> bool:
            return (
                flow_id,
                ids[column_qualified_name(upstream)],
                ids[column_qualified_name(downstream)],
            ) in after

        for bronze, silver, gold in (
            ("customer_id", "customer_id", "customer_id"),
            ("first_name", "full_name", "full_name"),
            ("middle_name", "full_name", "full_name"),
            ("last_name", "full_name", "full_name"),
            (
                "preferred_language",
                "preferred_language_code",
                "preferred_language_code",
            ),
        ):
            assert has_edge(
                f"bronze_crm.customers.{bronze}", f"silver_crm.customers.{silver}"
            )
            assert has_edge(
                f"silver_crm.customers.{silver}", f"gold_marketing.dim_customer.{gold}"
            )
        for upstream, downstream in (
            (
                "bronze_crm.customers.external_customer_id",
                "silver_crm.customers.source_customer_id",
            ),
            (
                "silver_crm.accounts.account_name",
                "gold_marketing.dim_account.account_name",
            ),
            (
                "silver_crm.campaigns.campaign_name",
                "gold_marketing.dim_campaign.campaign_name",
            ),
            (
                "silver_crm.activities.activity_timestamp",
                "gold_marketing.fact_campaign_interaction.interaction_timestamp",
            ),
            (
                "silver_crm.leads.created_date",
                "gold_marketing.fact_lead_conversion.days_to_conversion",
            ),
            (
                "silver_crm.leads.converted_date",
                "gold_marketing.fact_lead_conversion.days_to_conversion",
            ),
            (
                "silver_crm.activities.activity_type",
                "gold_marketing.fact_marketing_engagement.engagement_score",
            ),
            (
                "silver_crm.activities.activity_status",
                "gold_marketing.fact_marketing_engagement.engagement_score",
            ),
            (
                "silver_crm.opportunities.estimated_value",
                "gold_marketing.fact_opportunity.estimated_value",
            ),
        ):
            assert has_edge(upstream, downstream)

    second = seed(db)
    assert second.relationships == 0
    assert second.existing_relationships == len(expected)
    with db.begin():
        assert _relationships(db) == after
        db.expire_all()
        assert [
            (asset.id, asset.external_id, asset.updated_at, asset.metadata_json)
            for asset in db.scalars(select(Asset).order_by(Asset.id))
        ] == snapshot
        assert db.scalar(select(func.count()).select_from(SourceSystem)) == source_count
        assert (
            db.scalar(select(func.count()).select_from(AssetRelationshipType))
            == type_count
        )


def test_missing_source_does_not_create_assets(db: Session) -> None:
    # A missing demo Source System must leave unrelated catalogue records unchanged.
    with db.begin():
        asset_count = db.scalar(select(func.count()).select_from(Asset))
        source_count = db.scalar(select(func.count()).select_from(SourceSystem))
    with pytest.raises(RuntimeError, match="seed_unity_catalog_demo"):
        seed(db)
    assert db.scalar(select(func.count()).select_from(Asset)) == asset_count
    assert db.scalar(select(func.count()).select_from(SourceSystem)) == source_count


@pytest.mark.parametrize("problem", ["missing", "wrong_type", "archived"])
def test_invalid_endpoint_fails_without_partial_lineage(
    db: Session, problem: str
) -> None:
    seed_metadata(db)
    # Choose a late mapping to prove failure cannot leave earlier mappings committed.
    with db.begin():
        endpoint = db.scalars(
            select(Asset).where(
                Asset.external_qualified_name
                == column_qualified_name(MAPPINGS[-1].target)
            )
        ).one()
        if problem == "missing":
            db.delete(endpoint)
        elif problem == "wrong_type":
            # Replace the endpoint type without retaining incompatible column attributes.
            db.execute(
                delete(AssetAttributeValue).where(
                    AssetAttributeValue.asset_id == endpoint.id
                )
            )
            endpoint.asset_type_id = db.scalars(
                select(AssetType.id).where(AssetType.code == "table")
            ).one()
        else:
            endpoint.status = "archived"
        db.flush()
        before = _relationships(db)
    with pytest.raises(RuntimeError, match="(?i)demo lineage"):
        seed(db)
    assert _relationships(db) == before


@pytest.mark.parametrize(
    "problem",
    [
        "inactive",
        "missing_type",
        "inactive_source",
        "wrong_source_type",
        "restricted_pair",
    ],
)
def test_seed_respects_source_and_relationship_policy(
    db: Session, problem: str
) -> None:
    seed_metadata(db)
    with db.begin():
        source = db.scalars(
            select(SourceSystem).where(SourceSystem.code == SOURCE_CODE)
        ).one()
        flow = db.scalars(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == DATA_FLOW_CODE
            )
        ).one()
        if problem == "inactive":
            flow.is_active = False
        elif problem == "missing_type":
            db.delete(flow)
        elif problem == "inactive_source":
            source.is_active = False
        elif problem == "wrong_source_type":
            source.source_type = "mysql"
        else:
            column_type = db.scalars(
                select(AssetType.id).where(AssetType.code == "column")
            ).one()
            flow.constraints = [
                pair
                for pair in flow.constraints
                if pair.source_asset_type_id != column_type
            ]
        db.flush()
        before = _relationships(db)
    with pytest.raises((RuntimeError, HTTPException)):
        seed(db)
    assert _relationships(db) == before
