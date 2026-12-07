"""Reconciliation presents retained scan evidence without changing Asset lifecycle."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.history_model import AssetHistory
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_products.model import DataProduct, DataProductAsset
from app.domains.model import Domain
from app.main import app
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.unity_catalog.connector.mapping import qualified_name
from app.users.model import User
from tests.publication_fixture import publish_fixture


def test_reconciliation_read_uses_comparable_scans_and_respects_access(
    mysql_catalogue, monkeypatch
):
    # The migrated fixture owns an isolated PostgreSQL schema and never calls Databricks.
    engine, _ = mysql_catalogue
    with Session(engine) as db:
        source = SourceSystem(
            code="review", name="Reconciliation test", source_type="unity_catalog"
        )
        db.add(source)
        db.flush()
        older = datetime(2026, 11, 23)
        recent = older + timedelta(days=3)
        asset_types = {
            code: id for code, id in db.execute(select(AssetType.code, AssetType.id))
        }
        records = [
            ("catalog", ["risk"], "active", True, recent),
            ("schema", ["finance", "reporting"], "active", True, recent),
            ("view", ["finance", "reporting", "monthly"], "active", True, older),
            ("table", ["finance", "reporting", "seen"], "active", True, recent),
            ("table", ["finance", "reporting", "filtered"], "active", False, older),
            ("table", ["finance", "reporting", "retired"], "missing", True, older),
            ("table", ["risk", "restricted", "hidden"], "active", True, older),
        ]
        # Seed the already-resolved state a real scan or policy evaluation would retain.
        db.connection().execute(
            Asset.__table__.insert(),
            [
                {
                    "asset_type_id": asset_types[kind],
                    "source_system_id": source.id,
                    "origin": "discovered",
                    "name": path[-1],
                    "external_qualified_name": qualified_name(source.code, *path),
                    "status": status,
                    "scan_eligible": eligible,
                    "last_seen_at": seen,
                }
                for kind, path, status, eligible, seen in records
            ],
        )
        # Limited completed listings can support repeated omissions. A denied branch is grouped at its Catalog.
        enumerations = [
            {
                "container_identity": qualified_name(
                    source.code, "finance", "reporting"
                ),
                "asset_type_codes": ["table", "view"],
                "status": "limited",
            },
            {
                "container_identity": qualified_name(source.code, "risk"),
                "asset_type_codes": ["schema"],
                "status": "forbidden",
            },
        ]
        for day in (1, 2, 3, 4):
            db.add(
                SourceSystemSyncRun(
                    source_system_id=source.id,
                    trigger_type="manual",
                    status="partially_succeeded",
                    started_at=older + timedelta(days=day),
                    completed_at=older + timedelta(days=day, minutes=1),
                    scope_json={
                        "requested": {
                            "catalogs": ["risk"] if day == 4 else None,
                            "schemas": None,
                            "include_tables": True,
                        },
                        "enumerations": enumerations if day != 4 else [],
                    },
                )
            )
        db.flush()
        monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
        actor = User(id=1, role="admin")
        monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: actor)
        client = TestClient(app)
        url = f"/source-systems/{source.id}/reconciliation"
        response = client.get(url)
        assert response.status_code == 200, response.text
        results = {item["path"][-1]: item for item in response.json()["findings"]}
        assert {name: item["status"] for name, item in results.items()} == {
            "risk": "access_denied",
            "monthly": "not_seen",
            "retired": "confirmed_missing",
        }
        assert len(results["monthly"]["scan_ids"]) == 3
        assert (
            db.scalar(select(Asset.status).where(Asset.name == "monthly")) == "active"
        )

        # Direct URL access applies the same administrator rule as the tab.
        actor.role = "guest"
        assert client.get(url).status_code == 403


@pytest.mark.parametrize(
    "decision", ["confirm_source_removal", "retire_from_marketplace"]
)
def test_schema_decision_reviews_branch_and_preserves_published_release(
    mysql_catalogue, monkeypatch, decision
):
    # Publish a real release before testing the impact and durable decision against PostgreSQL.
    engine, _ = mysql_catalogue
    with Session(engine, expire_on_commit=False) as db:
        suffix = uuid4().hex
        actor = User(
            username=suffix,
            password="unused",
            email=f"{suffix}@example.test",
            role="admin",
        )
        db.add(actor)
        db.flush()
        domain = Domain(
            name=suffix, description="Finance", functional_owner_id=actor.id
        )
        db.add(domain)
        db.flush()
        source = SourceSystem(
            code=f"review-{suffix}",
            name=f"Unity review {suffix}",
            source_type="unity_catalog",
            data_domain_id=domain.id,
        )
        product = DataProduct(
            name=f"Finance Reporting {suffix}",
            definition="Published reporting",
            type="source-system aligned",
            update_frequency="daily",
            data_product_owner_id=actor.id,
            domain_id=domain.id,
            certification_status=False,
        )
        db.add_all([source, product])
        db.flush()
        assets = []
        for external_id, kind, names in [
            ("old-schema", "schema", ["finance", "reporting"]),
            ("old-output", "table", ["finance", "reporting", "output"]),
            ("replacement-schema", "schema", ["finance", "reporting"]),
            ("new-output", "table", ["finance", "reporting", "unrelated"]),
        ]:
            asset_type = db.scalar(select(AssetType.id).where(AssetType.code == kind))
            asset = Asset(
                asset_type_id=asset_type,
                source_system_id=source.id,
                origin="discovered",
                name=names[-1],
                external_id=external_id,
                external_qualified_name=qualified_name(source.code, *names),
                metadata_json={
                    "primary_key": None,
                    "foreign_keys": [],
                    "indexes": [],
                    "constraints": [],
                },
            )
            db.add(asset)
            assets.append(asset)
        db.flush()
        schema, output, replacement, unrelated = assets
        # The replacement uses the same path but its children belong to a different Schema identity.
        contains = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        for parent, child in [(schema, output), (replacement, unrelated)]:
            db.add(
                AssetRelationship(
                    relationship_type_id=contains,
                    source_asset_id=parent.id,
                    target_asset_id=child.id,
                )
            )
        db.add(DataProductAsset(data_product_id=product.id, asset_id=output.id))
        db.flush()
        release = publish_fixture(db, product, actor=actor)
        started = datetime.now(UTC).replace(tzinfo=None)
        db.add(
            SourceSystemSyncRun(
                source_system_id=source.id,
                trigger_type="manual",
                status="partially_succeeded",
                started_at=started,
                completed_at=started,
                scope_json={
                    "requested": {
                        "catalogs": None,
                        "schemas": None,
                        "include_tables": True,
                    },
                    "enumerations": [
                        {
                            "container_identity": schema.external_qualified_name,
                            "asset_type_codes": ["table", "view"],
                            "status": "forbidden",
                        }
                    ],
                },
            )
        )
        db.commit()
        monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
        monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: actor)
        client = TestClient(app)
        url = f"/source-systems/{source.id}/reconciliation/{schema.id}"
        response = client.get(f"{url}/impact")
        assert response.status_code == 200, response.text
        impact = response.json()
        assert impact["counts"] == {"schema": 1, "table": 1}
        assert impact["products"] == [
            {
                "id": product.id,
                "name": product.name,
                "version": release.version,
                "promised_output": True,
            }
        ]
        data = {
            "decision": decision,
            "evidence": "Verified with the Source System owner",
            "token": impact["token"],
        }
        assert (
            client.post(f"{url}/decision", json={**data, "token": "0" * 64}).status_code
            == 409
        )
        response = client.post(f"{url}/decision", json=data)
        assert response.status_code == 204, response.text

        # Existing Product references and release identity survive either decision.
        db.expire_all()
        saved = db.scalar(
            select(Asset)
            .where(Asset.id == output.id)
            .execution_options(include_excluded_assets=True)
        )
        assert saved is not None
        assert product.current_published_version == release.version
        assert (
            db.scalar(
                select(DataProductAsset.asset_id).where(
                    DataProductAsset.data_product_id == product.id
                )
            )
            == output.id
        )
        assert unrelated.status == "active" and unrelated.marketplace_retired_at is None
        history = db.scalar(
            select(AssetHistory)
            .where(AssetHistory.asset_id == output.id)
            .order_by(AssetHistory.id.desc())
            .limit(1)
        )
        assert (
            history is not None
            and history.provenance_json["evidence"] == data["evidence"]
        )
        if decision == "confirm_source_removal":
            assert saved.status == "missing" and saved.marketplace_retired_at is None
            assert product.compatibility_status == "broken"
        else:
            assert saved.status == "active" and saved.marketplace_retired_at is not None
            assert db.scalar(select(Asset.id).where(Asset.id == output.id)) is None
            assert product.compatibility_status == "not_assessed"
