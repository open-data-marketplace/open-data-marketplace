"""Keep nearest-owner measurement usable for a representative technical catalogue."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select, text

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.assets.ownership_service import resolve_ownership
from app.core.database.session import SessionLocal, engine
from app.data_management_maturity.service import get_overview
from app.domains.model import Domain
from app.users.model import User

pytestmark = [
    pytest.mark.skipif(
        engine.dialect.name != "postgresql"
        or not (engine.url.database or "").endswith("_test"),
        reason="requires isolated PostgreSQL ending in _test",
    ),
    pytest.mark.usefixtures("mysql_catalogue"),
]


def test_catalogue_ownership_completes_within_the_application_statement_budget() -> (
    None
):
    # Several thousand Columns must not cause a complete ownership aggregate for every Asset.
    with SessionLocal() as db:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        identity = uuid4().hex
        actor = User(
            username=f"owner-budget-{identity}",
            password="test-only",
            email="",
            role="admin",
        )
        db.add(actor)
        db.flush()
        domains = [
            Domain(
                name=f"Owner budget {identity} {i}",
                description="",
                functional_owner_id=actor.id,
            )
            for i in range(10)
        ]
        db.add_all(domains)
        db.flush()
        table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        column_type = db.scalar(select(AssetType).where(AssetType.code == "column"))
        contains = db.scalar(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == "contains"
            )
        )
        assert (
            table_type is not None and column_type is not None and contains is not None
        )
        parents = [
            Asset(
                name=f"Parent {i}",
                asset_type_id=table_type.id,
                data_domain_id=domain.id,
                resolved_domain_kind="domain",
                data_owner_id=actor.id,
                data_owner_since=datetime.now(UTC).replace(tzinfo=None),
            )
            for i, domain in enumerate(domains)
        ]
        db.add_all(parents)
        db.flush()
        children = [
            Asset(
                name=f"Column {i}",
                asset_type_id=column_type.id,
                data_domain_id=domains[i % 10].id,
                resolved_domain_kind="domain",
            )
            for i in range(3000)
        ]
        db.add_all(children)
        db.flush()
        db.add_all(
            [
                AssetRelationship(
                    relationship_type_id=contains.id,
                    source_asset_id=parents[i % 10].id,
                    target_asset_id=child.id,
                )
                for i, child in enumerate(children)
            ]
        )
        db.flush()

        # Keep the real application timeout, rather than concealing repeated work with a larger test budget.
        assert db.scalar(text("SHOW statement_timeout")) == "5s"
        overview = get_overview(
            db, actor, kpi_keys=["data_assets_without_effective_data_owner"]
        )
        assert len(overview.summary) == 1
        metric = overview.summary[0]
        assert metric.denominator == 3010 and metric.numerator == 0
        assert resolve_ownership(children[0], db).effective is not None
        assert resolve_ownership(children[-1], db).effective is not None
        db.rollback()
