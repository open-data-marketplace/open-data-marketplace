"""Verify exact-domain containment against the migrated PostgreSQL catalogue."""

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, aliased

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.audit.context import AuditContext, bind_audit_context
from app.authorization.agent_scope import scoped_agent_session
from app.authorization.principal import AgentPrincipal
from app.data_products.model import DataProduct, DataProductAsset
from app.domains.model import Domain
from app.mcp.navigation import _asset
from app.source_systems.model import SourceSystem
from app.users.model import User


@pytest.fixture
def catalogue(migration_catalogue):
    # Each agent inherits from its own Product; both use the same schema and compiled queries.
    engine, _ = migration_catalogue
    with Session(engine) as db, db.begin():
        bind_audit_context(
            db, AuditContext.for_system("internal-maintenance", source="system")
        )
        owner = User(
            username="scope-fixture", email="scope@example.test", password="unused"
        )
        db.add(owner)
        db.flush()
        domains = [
            Domain(
                name=label, description="Scope fixture", functional_owner_id=owner.id
            )
            for label in ("Scope A", "Scope B", "Scope empty")
        ]
        sources = [
            SourceSystem(code=code, name=code, source_type="postgresql")
            for code in ("scope_a", "scope_b", "scope_hidden")
        ]
        db.add_all([*domains, *sources])
        db.flush()
        products = [
            DataProduct(
                name=domain.name,
                definition="Scope fixture",
                type="subject-oriented",
                update_frequency="daily",
                data_product_owner_id=owner.id,
                domain_id=domain.id,
                certification_status=False,
            )
            for domain in domains[:2]
        ]
        db.add_all(products)
        db.flush()
        types = dict(db.execute(select(AssetType.code, AssetType.id)).all())
        edges = dict(
            db.execute(
                select(AssetRelationshipType.code, AssetRelationshipType.id)
            ).all()
        )
        # A is allowed its explicit root. B's explicit membership stops inheritance at Asset 50.
        assets = [
            Asset(
                id=identity,
                name=f"Asset {identity}",
                asset_type_id=types["table"],
                source_system_id=sources[source].id,
                product_family_id=products[family].family_id
                if family is not None
                else None,
            )
            for identity, source, family in (
                (10, 0, 0),
                (20, 0, None),
                (30, 0, None),
                (40, 0, None),
                (50, 1, 1),
                (60, 1, None),
                (70, 2, None),
            )
        ]
        db.add_all(assets)
        db.flush()
        db.add_all(
            [
                DataProductAsset(data_product_id=products[0].id, asset_id=10),
                DataProductAsset(data_product_id=products[1].id, asset_id=50),
            ]
        )
        # Test that reconverging paths and defensive handling of a cycle do not multiply rows.
        db.connection().execute(
            AssetRelationship.__table__.insert(),
            [
                dict(
                    relationship_type_id=edges[kind],
                    source_asset_id=parent,
                    target_asset_id=child,
                )
                for kind, parent, child in (
                    ("contains", 10, 20),
                    ("contains", 10, 30),
                    ("contains", 20, 40),
                    ("contains", 30, 40),
                    ("contains", 40, 20),
                    ("contains", 40, 50),
                    ("contains", 50, 60),
                    ("data_flow", 10, 70),
                )
            ],
        )
        principals = [
            AgentPrincipal(i, i, domain.name, domain.id, "reader", frozenset())
            for i, domain in enumerate(domains, 1)
        ]
        source_ids = [source.id for source in sources]
    return engine, principals, source_ids, types["column"], edges["contains"]


def test_scope_preserves_exact_domain_through_cycles_aliases_and_sources(catalogue):
    engine, (agent_a, agent_b, agent_empty), source_ids, _, _ = catalogue
    asset_alias = aliased(Asset)
    with Session(engine) as db:
        db.execute(text("SET LOCAL statement_timeout = '5s'"))
        with scoped_agent_session(db, agent_a):
            assert db.scalars(
                select(asset_alias.id).order_by(asset_alias.id)
            ).all() == [10, 20, 30, 40]
            assert db.scalars(select(SourceSystem.id)).all() == [source_ids[0]]
            relationships = db.execute(
                select(
                    AssetRelationship.source_asset_id, AssetRelationship.target_asset_id
                )
            ).all()
            assert set(relationships) == {
                (10, 20),
                (10, 30),
                (20, 40),
                (30, 40),
                (40, 20),
            }
        with scoped_agent_session(db, agent_b):
            assert db.scalars(
                select(asset_alias.id).order_by(asset_alias.id)
            ).all() == [50, 60]
            assert db.scalars(select(SourceSystem.id)).all() == [source_ids[1]]
        with scoped_agent_session(db, agent_empty):
            assert db.scalars(select(asset_alias.id)).all() == []
            assert db.scalars(select(SourceSystem.id)).all() == []
        assert db.scalar(select(func.count(Asset.id))) == 7
        # Quality navigation is also called outside the MCP scope wrapper.
        _asset(db, agent_a, 40)
        with pytest.raises(HTTPException) as denied:
            _asset(db, agent_a, 60)
        assert denied.value.status_code == 404


def test_large_scope_keeps_exact_total_and_bounded_pages(catalogue):
    engine, (agent, _, _), source_ids, column_type, contains = catalogue
    with Session(engine) as db, db.begin():
        db.execute(text("SET LOCAL statement_timeout = '5s'"))
        # Fixture-only inserts in the isolated schema leave real constraints in place.
        db.connection().execute(
            text("""
                INSERT INTO asset (id, name, asset_type_id, source_system_id)
                SELECT n, 'Scoped column ' || n, :column_type, :source_id
                FROM generate_series(1000, 11499) AS n
            """),
            {"column_type": column_type, "source_id": source_ids[0]},
        )
        db.connection().execute(
            text("""
                INSERT INTO asset_relationship (relationship_type_id, source_asset_id, target_asset_id)
                SELECT :contains, 20, n FROM generate_series(1000, 11499) AS n
            """),
            {"contains": contains},
        )
        with scoped_agent_session(db, agent):
            assert db.scalar(select(func.count(Asset.id))) == 10_504
            assert db.scalars(select(Asset.id).order_by(Asset.id).limit(5)).all() == [
                10,
                20,
                30,
                40,
                1000,
            ]
            assert db.scalars(
                select(Asset.id).order_by(Asset.id.desc()).limit(2)
            ).all() == [11499, 11498]
            _asset(db, agent, 11499)
