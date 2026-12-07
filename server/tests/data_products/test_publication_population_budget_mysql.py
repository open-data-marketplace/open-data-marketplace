"""Keep publication population checks bounded when cached plans outlive catalogue growth."""

import pytest
from fastapi import HTTPException
from psycopg import Connection as PostgreSQLConnection
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.core.database.session import engine
from app.data_products.publication_schemas import OutputElement
from app.data_products.publication_service import complete_schema_outputs
from app.domains.model import Domain
from app.users.model import User

pytestmark = [
    pytest.mark.skipif(
        engine.dialect.name != "postgresql"
        or not (engine.url.database or "").endswith("_test"),
        reason="requires an isolated PostgreSQL database ending in _test",
    ),
    pytest.mark.usefixtures("mysql_catalogue"),
]


def test_cached_publication_population_plan_remains_bounded_and_respects_visibility() -> (
    None
):
    # A plan prepared for a small catalogue must still publish the same table after a large scan.
    with Session(engine, autoflush=False) as db:
        driver = db.connection().connection.driver_connection
        assert isinstance(driver, PostgreSQLConnection)
        previous_threshold = driver.prepare_threshold
        driver.prepare_threshold = 0
        try:
            db.execute(text("SET LOCAL plan_cache_mode = force_generic_plan"))
            assert db.scalar(text("SHOW statement_timeout")) == "5s"
            table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
            column_type = db.scalar(select(AssetType).where(AssetType.code == "column"))
            contains = db.scalar(
                select(AssetRelationshipType).where(
                    AssetRelationshipType.code == "contains"
                )
            )
            assert (
                table_type is not None
                and column_type is not None
                and contains is not None
            )
            owner = User(
                username="publication-budget",
                password="test-only",
                email="",
                role="admin",
            )
            db.add(owner)
            db.flush()
            domain = Domain(
                name="Publication budget", description="", functional_owner_id=owner.id
            )
            db.add(domain)
            db.flush()
            table = Asset(
                data_domain_id=domain.id,
                name="Publication budget table",
                asset_type_id=table_type.id,
                external_qualified_name="publication_budget.table",
            )
            columns = [
                Asset(
                    data_domain_id=domain.id,
                    name=f"column_{i}",
                    asset_type_id=column_type.id,
                    external_qualified_name=f"publication_budget.table.column_{i}",
                )
                for i in range(2)
            ]
            db.add_all([table, *columns])
            db.flush()
            db.add_all(
                [
                    AssetRelationship(
                        relationship_type_id=contains.id,
                        source_asset_id=table.id,
                        target_asset_id=column.id,
                    )
                    for column in columns
                ]
            )
            db.flush()
            outputs = {
                "table": (
                    OutputElement(
                        logical_name="table",
                        kind="table",
                        qualified_name=table.external_qualified_name or "",
                    ),
                    table,
                )
            }
            # Cache the real locked query before the next scan expands this uncommitted catalogue.
            for _ in range(6):
                assert len(complete_schema_outputs(db, outputs)[0]) == 3
            db.add_all(
                [
                    Asset(
                        name=f"Unrelated column {i}",
                        asset_type_id=column_type.id,
                        data_domain_id=domain.id,
                    )
                    for i in range(3000)
                ]
            )
            db.flush()
            assert len(complete_schema_outputs(db, outputs)[0]) == 3

            # Excluded children remain hidden, and an excluded parent cannot expose a population.
            db.execute(
                update(Asset)
                .where(Asset.id == columns[0].id)
                .values(scan_eligible=False)
            )
            assert len(complete_schema_outputs(db, outputs)[0]) == 2
            db.execute(
                update(Asset).where(Asset.id == table.id).values(scan_eligible=False)
            )
            with pytest.raises(HTTPException) as rejected:
                complete_schema_outputs(db, outputs)
            assert rejected.value.status_code == 422
            assert "SCHEMA_POPULATION_INCOMPLETE" in str(rejected.value.detail)
        finally:
            # Keep planner experiments and test rows out of the next pooled request.
            driver.prepare_threshold = previous_threshold
            db.rollback()
