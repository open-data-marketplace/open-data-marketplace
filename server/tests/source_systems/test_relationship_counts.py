"""Optional exact incident counts preserve catalogue visibility and source loading."""

from sqlalchemy import func, or_, select, text, update

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.core.database.session import SessionLocal
from app.source_systems import service
from app.source_systems.model import SourceSystem
from tests.source_systems.test_source_operations_api_mysql import client
from tests.source_systems.test_source_operations_api_mysql import context as context
from tests.source_systems.test_source_operations_api_mysql import (
    operations_actor_id as operations_actor_id,
)
from tests.source_systems.test_source_operations_api_mysql import (
    pytestmark as pytestmark,
)


def test_disjoint_counts_exact_visibility_and_independent_detail(context):
    # Internal, self, incoming/outgoing cross-source and unassigned endpoints count records once; missing stays visible.
    source, actor = context
    with SessionLocal() as db, db.begin():
        other = SourceSystem(code="count_other", name="Other", source_type="mysql")
        db.add(other)
        db.flush()
        kind = db.scalar(select(AssetType.id).where(AssetType.code == "table"))
        relation = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        nodes = [
            Asset(
                name=str(n),
                asset_type_id=kind,
                source_system_id=s,
                status="missing" if n == 1 else "active",
                scan_eligible=n != 4,
            )
            for n, s in enumerate([source, source, other.id, None, source])
        ]
        db.add_all(nodes)
        db.flush()
        # Domain assignment initialization runs on creation; seed the persisted policy exclusion afterwards.
        db.connection().execute(
            update(Asset.__table__)
            .where(Asset.id == nodes[4].id)
            .values(scan_eligible=False)
        )
        db.add_all(
            [
                AssetRelationship(
                    source_asset_id=nodes[a].id,
                    target_asset_id=nodes[b].id,
                    relationship_type_id=relation,
                )
                for a, b in [(0, 1), (0, 0), (0, 2), (2, 0), (3, 0), (4, 0), (0, 4)]
            ]
        )
    with SessionLocal() as db:
        ids = select(Asset.id).where(Asset.source_system_id == source)
        old = db.scalar(
            select(func.count())
            .select_from(AssetRelationship)
            .where(
                or_(
                    AssetRelationship.source_asset_id.in_(ids),
                    AssetRelationship.target_asset_id.in_(ids),
                )
            )
        )
        assert old == service.read_relationship_count(source, db).count == 5
    # Ordinary authenticated readers retain catalogue access, but no scan-management authority is conferred.
    actor[0].role = "user"
    response = client.get(f"/source-systems/{source}?include_relationship_count=false")
    assert response.status_code == 200 and response.json()["relationship_count"] is None
    assert client.get(f"/source-systems/{source}/relationship-count").json() == {
        "count": 5,
        "status": "available",
    }


def test_optional_timeout_rolls_back_savepoint(context, monkeypatch):
    # Count failure is bounded and explicit, with no aborted transaction leaking into source/history reads.
    source, _ = context
    monkeypatch.setattr(
        service, "relationship_count_statement", lambda _: text("SELECT pg_sleep(0.1)")
    )
    with SessionLocal() as db:
        db.execute(text("SET LOCAL statement_timeout='10ms'"))
        result = service.read_relationship_count(source, db)
        assert result.count is None and result.status == "unavailable"
        assert db.scalar(text("SELECT 42")) == 42


def test_anonymous_count_is_not_a_catalogue_authorization_bypass(context):
    # Optional count routing uses the same authenticated dependency as source detail.
    from app.core.dependencies import get_current_user
    from app.main import app

    source, _ = context
    override = app.dependency_overrides.pop(get_current_user)
    try:
        assert (
            client.get(f"/source-systems/{source}/relationship-count").status_code
            == 401
        )
        assert (
            client.get(
                f"/source-systems/{source}?include_relationship_count=false"
            ).status_code
            == 401
        )
    finally:
        app.dependency_overrides[get_current_user] = override
