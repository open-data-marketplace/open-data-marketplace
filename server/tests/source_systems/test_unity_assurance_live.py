"""Explicit live OSS coverage uses disposable catalogs and an isolated PostgreSQL application schema."""

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import cast
from uuid import uuid4

import httpx2 as httpx
import pytest
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import func, select, text

from app.assets.model import AssetRelationship, AssetRelationshipType
from app.assets.relationship_service import create_relationship
from app.assets.schemas import AssetRelationshipCreate
from app.audit.model import AuditRecord
from app.connectors.errors import ConnectorPermissionError
from app.data_products.model import DataProduct, DataProductRelease
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.model import SourceSystemConnection
from app.source_systems.operations_service import (
    test_source_connection as check_connection,
)
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput, ScopeRuleInput
from app.source_systems.sync_service import run_source_system_sync
from app.unity_catalog.catalog_discovery import discover_catalogs
from app.unity_catalog.connector.client import UnityCatalogRestClient
from tests.connectors.unity_catalog.test_unity_catalog_views_mysql import configure
from tests.connectors.unity_catalog.test_unity_identity_mysql import assets
from tests.data_products.test_release_schema_snapshot_mysql import (
    ScanWorld,
    publish_scanned,
)
from tests.source_systems.test_scan_policy_mysql import apply, draft
from tests.source_systems.test_scan_policy_mysql import world as world

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_UNITY_ASSURANCE_LIVE") != "1",
    reason="explicit disposable local OSS Unity provider test",
)


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_live_declared_lineage_publication_and_distinct_replacement(
    world, monkeypatch, mode
):
    # The direct local fixture is known to run with authorization disabled.
    monkeypatch.setenv("UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT", "8081")
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    # No source13 settings or provider objects are touched; every deletion verifies a freshly recorded native catalog ID.
    db, factory, admin, source, domains = world
    # Shared provider mutations are forbidden while another public development scan is active.
    if (
        db.scalar(text("SELECT to_regclass('public.source_system_sync_run')"))
        is not None
    ):
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM public.source_system_sync_run WHERE status IN ('queued','running')"
                )
            )
            == 0
        )
    db.rollback()
    configure(world, namespace_exclusions=False)
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    connection.host, connection.port = "localhost", 8081
    db.commit()
    namespace = "assurance_" + uuid4().hex[:12]
    catalogs = [namespace + "_a", namespace + "_b"]
    created = {}
    client = httpx.Client(
        base_url="http://localhost:8081/api/2.1/unity-catalog", timeout=20
    )
    columns = [
        dict(
            name="id",
            type_name="LONG",
            type_text="bigint",
            type_json=json.dumps(
                dict(name="id", type="long", nullable=False, metadata={})
            ),
            nullable=False,
            position=0,
        )
    ]

    def full_scan(expected="succeeded", *, scheduled=False):
        # Explicit root scope isolates this test from both unsuffixed and ten-replica fixtures.
        run = enqueue_source_sync(
            source,
            db,
            trigger_type="scheduled" if scheduled else "manual",
            requested_scope=TypeAdapter(dict[str, JsonValue]).validate_python(
                {"catalogs": catalogs}
            ),
        )
        db.commit()
        result = run_source_system_sync(run.id, session_factory=factory)
        db.expire_all()
        assert result.status == expected, (
            result.status,
            result.error_code,
            result.error_message,
        )
        return result

    try:
        for catalog in catalogs:
            response = client.post(
                "/catalogs",
                json=dict(name=catalog, properties={"assurance.owner": namespace}),
            )
            assert response.status_code == 200
            created[catalog] = response.json()["id"]
            assert (
                client.post(
                    "/schemas", json=dict(catalog_name=catalog, name="owned")
                ).status_code
                == 200
            )
        target = dict(
            name="target",
            catalog_name=catalogs[1],
            schema_name="owned",
            table_type="EXTERNAL",
            data_source_format="CSV",
            storage_location=(
                Path(__file__).resolve().parents[3]
                / "test_unity_catalog"
                / ".runtime"
                / "data"
                / namespace
            ).as_uri(),
            columns=columns,
        )
        response = client.post("/tables", json=target)
        assert response.status_code == 200
        original_native = response.json()["table_id"]
        upstream_name = catalogs[1] + ".owned.target"
        view = dict(
            target,
            name="declared_view",
            catalog_name=catalogs[0],
            table_type="VIEW",
            view_definition="SELECT id, CAST(id AS DECIMAL(9,2)) AS amount FROM "
            + upstream_name,
            columns=columns
            + [
                dict(
                    name="amount",
                    type_name="DECIMAL",
                    type_text="decimal(9,2)",
                    type_json=json.dumps(
                        dict(
                            name="amount",
                            type="decimal(9,2)",
                            nullable=True,
                            metadata={},
                        )
                    ),
                    nullable=True,
                    position=1,
                    type_precision=9,
                    type_scale=2,
                ),
            ],
            view_dependencies={
                "dependencies": [{"table": {"table_full_name": upstream_name}}]
            },
        )
        assert client.post("/tables", json=view).status_code == 200
        # Exercise the normal API services before the worker, including catalog-only persistence.
        checked = check_connection(source.id, db, admin, catalogs[0])
        assert checked.success and checked.catalogs_visible
        assert [(item.kind, item.status) for item in checked.metadata_samples] == [
            ("table", "unavailable"),
            ("view", "verified"),
        ]
        catalog_run = discover_catalogs(source.id, db, admin)
        assert (
            catalog_run.status == "succeeded" and catalog_run.containers_discovered >= 2
        )
        # Publish one exact rule for each isolated catalog using the supported policy workflow.
        rules, assignments = [], []
        for name in catalogs:
            key = str(uuid4())
            rules.append(
                ScopeRuleInput(
                    name=name,
                    kind="catalog",
                    match="exact",
                    pattern=name,
                    action="include",
                    logical_key=key,
                )
            )
            assignments.append(
                DomainRuleInput(
                    name=name,
                    kind="catalog",
                    match="exact",
                    pattern=name,
                    action="domain",
                    domain_id=domains[1].id,
                    logical_key=key,
                )
            )
        apply(
            world,
            draft(world, PolicyInput(scope_rules=rules, domain_rules=assignments)),
        )
        initial = full_scan()
        counts = {}
        for a in assets(world):
            counts[a.asset_type.code] = counts.get(a.asset_type.code, 0) + 1
            if a.asset_type.code == "column":
                facts = a.metadata_json["_source_sync"]["schema_observation"]["facts"]
                assert (
                    a.name,
                    facts["data_type"].lower(),
                    facts["native_type"].lower(),
                ) in {("id", "long", "bigint"), ("amount", "decimal", "decimal(9,2)")}
        assert counts == {"catalog": 2, "schema": 2, "table": 1, "view": 1, "column": 3}
        print(f"{mode} OSS baseline {counts}")
        assert initial.lineage_result and initial.lineage_result.complete
        table = next(a for a in assets(world) if a.name == "target")
        downstream = next(a for a in assets(world) if a.name == "declared_view")
        observations = db.scalars(
            select(SourceLineageObservation).where(
                SourceLineageObservation.source_system_id == source.id
            )
        ).all()
        assert {(o.upstream_asset_id, o.downstream_asset_id) for o in observations} == {
            (table.id, downstream.id)
        }
        # Publication uses supported application services and snapshots actual collected columns, never a handwritten release.
        product = DataProduct(
            name=namespace,
            definition="Live declared dependency",
            type="subject-oriented",
            update_frequency="daily",
            domain_id=domains[1].id,
            data_product_owner_id=admin.id,
            certification_status=False,
            ownership_acknowledged=True,
        )
        db.add(product)
        db.commit()
        published = publish_scanned(ScanWorld(db, admin, [product]), table)
        db.commit()
        # Replay permission-filtered responses from the real local provider without changing grants.
        original_get = UnityCatalogRestClient._get

        def rows(payload: dict[str, object], key: str) -> list[dict[str, object]]:
            # Controlled responses only mutate dictionary rows returned by this fixture.
            return cast(list[dict[str, object]], payload.get(key, []))

        def filtered_get(self, path, query, **_kwargs):
            operation = path.rsplit("/", 1)[-1]
            if operation == "catalogs" and query.get("page_token") is None:
                return {"next_page_token": "visibility-test-continuation"}
            if (
                operation == "catalogs"
                and query.get("page_token") == "visibility-test-continuation"
            ):
                query = {
                    key: value for key, value in query.items() if key != "page_token"
                }
            payload = original_get(self, path, query)
            if operation == "catalogs":
                payload["catalogs"] = [
                    row
                    for row in rows(payload, "catalogs")
                    if row["name"] != catalogs[1]
                ]
            if operation == "tables" and query.get("catalog_name") == catalogs[0]:
                for row in rows(payload, "tables"):
                    row["browse_only"] = True
                    row["columns"] = []
            return payload

        with monkeypatch.context() as controlled:
            controlled.delenv("UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT")
            controlled.setattr(UnityCatalogRestClient, "_get", filtered_get)
            limited = full_scan("partially_succeeded")
        db.refresh(table)
        db.refresh(product)
        assert table.status == "active" and limited.assets_marked_missing == 0
        assert product.compatibility_status != "broken"
        assert all(a.status == "active" for a in assets(world))

        def shortened_get(self, path, query, **_kwargs):
            payload = original_get(self, path, query)
            if path.endswith("/tables") and query.get("catalog_name") == catalogs[1]:
                # Catalog and schema remain visible while the table is silently filtered out.
                payload["tables"] = []
            if path.endswith("/tables") and query.get("catalog_name") == catalogs[0]:
                for row in rows(payload, "tables"):
                    # A well-typed but shorter array does not distinguish removal from redaction.
                    row["columns"] = rows(row, "columns")[:1]
            return payload

        with monkeypatch.context() as controlled:
            controlled.delenv("UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT")
            controlled.setattr(UnityCatalogRestClient, "_get", shortened_get)
            shortened = full_scan("partially_succeeded")
        db.refresh(product)
        assert (
            shortened.assets_marked_missing == 0
            and product.compatibility_status != "broken"
        )
        assert len(assets(world)) == 9 and all(
            a.status == "active" for a in assets(world)
        )

        def denied_get(self, path, query, **_kwargs):
            if path.endswith("/tables") and query.get("catalog_name") == catalogs[1]:
                raise ConnectorPermissionError()
            # Simulate a browse-only page followed by an ordinary terminal page.
            if query.get("page_token") == "fixture-terminal":
                return {"tables": []}
            payload = original_get(self, path, query)
            if path.endswith("/tables") and query.get("catalog_name") == catalogs[0]:
                for row in rows(payload, "tables"):
                    row["browse_only"] = True
                    for column in rows(row, "columns"):
                        column["type_name"] = None
                        column["type_text"] = ""
                payload["next_page_token"] = "fixture-terminal"
            return payload

        def redacted_type_name(self, path, query, **_kwargs):
            payload = original_get(self, path, query)
            if path.endswith("/tables") and query.get("catalog_name") == catalogs[1]:
                for row in rows(payload, "tables"):
                    for column in rows(row, "columns"):
                        column.pop("type_name", None)
            return payload

        with monkeypatch.context() as controlled:
            controlled.setattr(UnityCatalogRestClient, "_get", redacted_type_name)
            full_scan()
        db.refresh(product)
        assert product.compatibility_status != "broken"
        for column in assets(world):
            if (
                column.asset_type.code == "column"
                and "/target/" in column.external_qualified_name
            ):
                assert (
                    column.metadata_json["_source_sync"]["attributes"][
                        "data_type"
                    ].lower()
                    == "long"
                )

        with monkeypatch.context() as controlled:
            controlled.setattr(UnityCatalogRestClient, "_get", denied_get)
            denied = full_scan("partially_succeeded", scheduled=True)
        assert denied.assets_marked_missing == 0
        assert all(a.status == "active" for a in assets(world))
        db.refresh(product)
        assert product.compatibility_status != "broken"

        full_scan()
        assert len(assets(world)) == 9

        release = db.get_one(DataProductRelease, published.id)
        baseline = deepcopy(release.schema_snapshot)
        table.description = "Manual assurance annotation"
        relation_type = db.scalar(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == "data_flow"
            )
        )
        # Use the real domain entry point; a reverse manual flow is valid and distinct from the provider's upstream edge.
        db.commit()
        before_manual = db.scalar(select(func.count()).select_from(AuditRecord))
        manual = create_relationship(
            AssetRelationshipCreate(
                source_asset_id=downstream.id,
                target_asset_id=table.id,
                relationship_type_id=relation_type.id,
                metadata_json={"purpose": "Manual assurance feedback flow"},
            ),
            db,
            admin,
        )
        audit_after_manual = db.scalar(select(func.count()).select_from(AuditRecord))
        assert audit_after_manual > before_manual
        relationship_id, original_id = manual.id, table.id
        original_row = client.get("/tables/" + upstream_name).json()
        assert client.delete("/tables/" + upstream_name).status_code == 200

        def sibling_unavailable(self, path, query, **_kwargs):
            # A forbidden sibling must not block real absence in the independently trusted catalog.
            if path.endswith("/tables") and query.get("catalog_name") == catalogs[0]:
                raise ConnectorPermissionError()
            return original_get(self, path, query)

        with monkeypatch.context() as controlled:
            controlled.setattr(UnityCatalogRestClient, "_get", sibling_unavailable)
            full_scan("partially_succeeded")
        db.refresh(table)
        db.refresh(product)
        assert table.status == "missing" and product.compatibility_status == "broken"
        assert sum(a.status == "missing" for a in assets(world)) == 2
        assert len(assets(world)) == 9
        print(f"{mode} OSS deletion: 7 active and 2 missing")

        def reappeared_get(self, path, query, **_kwargs):
            # Replaying the original provider ID exercises recovery without pretending OSS reused the ID.
            payload = original_get(self, path, query)
            if path.endswith("/tables") and query.get("catalog_name") == catalogs[1]:
                payload["tables"] = [original_row]
            return payload

        with monkeypatch.context() as controlled:
            controlled.setattr(UnityCatalogRestClient, "_get", reappeared_get)
            full_scan()
        db.refresh(table)
        db.refresh(product)
        assert table.id == original_id and table.status == "active"
        # OSS supplies no native column ID, so a reappearing column starts a new name-only generation.
        # The prior release retains its historical breaking finding because that column identity is unproven.
        assert product.compatibility_status == "broken"
        recovered = assets(world)
        assert sum(a.status == "active" for a in recovered) == 9
        assert [
            (a.asset_type.code, a.name) for a in recovered if a.status == "missing"
        ] == [("column", "id")]
        full_scan()

        response = client.post("/tables", json=target)
        assert (
            response.status_code == 200
            and response.json()["table_id"] != original_native
        )
        full_scan()
        db.refresh(table)
        replacement = next(
            a for a in assets(world) if a.name == "target" and a.status == "active"
        )
        assert replacement.id != original_id and table.status == "missing"
        after = assets(world)
        assert sum(a.status == "active" and a.scan_eligible for a in after) == 9
        assert sum(a.status == "missing" for a in after) == 3
        print(f"{mode} OSS recreation: 9 active and 3 retained missing identities")
        assert table.description == "Manual assurance annotation"
        assert replacement.description != table.description
        assert (
            db.get_one(AssetRelationship, relationship_id).target_asset_id
            == original_id
        )
        db.refresh(release)
        assert release.schema_snapshot == baseline
        assert (
            db.scalar(select(func.count()).select_from(AuditRecord))
            == audit_after_manual
        )
    finally:
        db.rollback()
        for name, identity in created.items():
            current = client.get("/catalogs/" + name)
            assert current.status_code == 200 and current.json()["id"] == identity
            assert current.json()["properties"]["assurance.owner"] == namespace
            assert (
                client.delete("/catalogs/" + name, params={"force": "true"}).status_code
                == 200
            )
            assert client.get("/catalogs/" + name).status_code == 404
        client.close()
