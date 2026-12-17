"""Verify catalog scans and quality submissions against persisted source policy."""

from uuid import uuid4

from pydantic import SecretStr
from sqlalchemy import select

from app.assets.model import Asset
from app.core.credentials import encrypt_password
from app.external_applications.scan_model import ApplicationCatalogScanRequest
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput, ScopeRuleInput
from app.source_systems.sync_service import run_source_system_sync
from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan
from tests.external_applications.http_contract.support import status
from tests.source_systems.test_scan_policy_mysql import apply, draft

OPERATIONS = {
    "GET /application/scan-scope",
    "POST /application/catalog-scan-jobs",
    "GET /application/catalog-scan-jobs/{job_id}",
    "GET /application/data-quality/mappings",
    "POST /application/data-quality/scan-jobs",
    "GET /application/data-quality/scan-jobs/{run_id}",
}


def test_catalogue_and_quality_queue_authority(http_api, api_database, api_owner):
    # Discover an actual catalogue through the existing loopback Unity provider.
    owner, _, domain, foreign = api_owner
    with api_database() as db:
        source = SourceSystem(
            code=f"http_unity_{domain.id}",
            name="Unity API fixture",
            source_type="mysql",
            data_domain_id=domain.id,
        )
        db.add(source)
        db.flush()
        db.add(
            SourceSystemConnection(
                source_system_id=source.id,
                connector_type="mysql",
                host="127.0.0.1",
                port=3306,
                username="fixture",
                is_enabled=True,
            )
        )
        db.commit()
        world = db, api_database, owner, source, [domain, foreign]
        with provider(world):
            selection_key = str(uuid4())
            apply(
                world,
                draft(
                    world,
                    PolicyInput(
                        scope_rules=[
                            ScopeRuleInput(
                                name="Included",
                                kind="catalog",
                                match="glob",
                                pattern="*",
                                action="include",
                                logical_key=selection_key,
                            )
                        ],
                        domain_rules=[
                            DomainRuleInput(
                                name="Included",
                                kind="catalog",
                                match="glob",
                                pattern="*",
                                action="domain",
                                domain_id=domain.id,
                                logical_key=selection_key,
                            )
                        ],
                    ),
                ),
            )
            baseline = scan(world)
            assert baseline.status == "succeeded", baseline.error_code
            scope = http_api.call("GET /application/scan-scope").json()
            main = next(
                item for item in scope["items"] if item["catalog_name"] == "main"
            )
            assert main["source_system_id"] == source.id
            body = {
                "source_system_id": source.id,
                "catalog_id": main["catalog_id"],
                "expected_scope_revision": main["scope_revision"],
            }
            headers = {"Idempotency-Key": str(uuid4())}
            job = http_api.call(
                "POST /application/catalog-scan-jobs",
                expected=202,
                json=body,
                headers=headers,
            ).json()
            assert job["catalog_id"] == main["catalog_id"]
            token = http_api.credentials["all"].token
            replay = http_api.request(
                "POST",
                "/application/catalog-scan-jobs",
                token=token,
                headers=headers,
                json=body,
            )
            status(replay, 202)
            assert replay.json()["id"] == job["id"]
            receipt = db.scalar(
                select(ApplicationCatalogScanRequest).where(
                    ApplicationCatalogScanRequest.public_id == job["id"]
                )
            )
            assert receipt is not None and receipt.run_id is not None
            assert receipt.application_id == http_api.credentials["all"].application_id
            db.rollback()
            completed = run_source_system_sync(
                receipt.run_id, session_factory=api_database
            )
            assert completed.status == "succeeded", completed.error_code
            job_path = f"/application/catalog-scan-jobs/{job['id']}"
            read = http_api.call(
                "GET /application/catalog-scan-jobs/{job_id}", path=job_path
            ).json()
            assert read["status"] == completed.status and read["metadata"]["complete"]
            assert read["metadata"]["counts"]["tables_discovered"] == 1
            status(
                http_api.request(
                    "GET", job_path, token=http_api.credentials["foreign"].token
                ),
                404,
            )
            status(
                http_api.request(
                    "GET", job_path, token=http_api.credentials["read_only"].token
                ),
                404,
            )

        catalog = db.get_one(Asset, main["catalog_id"])
        soda = SourceSystem(
            code=f"http_soda_{domain.id}", name="Soda API fixture", source_type="soda"
        )
        db.add(soda)
        db.flush()
        datasource = str(uuid4())
        db.add(
            SourceSystemConnection(
                source_system_id=soda.id,
                connector_type="soda",
                host="cloud.soda.io",
                port=443,
                username="fixture",
                encrypted_password=encrypt_password(SecretStr("local-test-only")),
                is_enabled=True,
                credential_version=1,
                connection_options_json={
                    "datasource_ids": [datasource],
                    "catalog_asset_ids": {datasource: catalog.id},
                    "datasource_names": {datasource: "Fixture catalogue"},
                    "target_connections": [
                        {
                            "source_system_id": source.id,
                            "selected_catalog_ids": [catalog.id],
                        }
                    ],
                    "selected_catalog_locators": {
                        str(catalog.id): catalog.external_qualified_name
                    },
                },
            )
        )
        db.commit()
        mappings = http_api.call("GET /application/data-quality/mappings").json()
        assert [
            (item["catalog_asset_id"], item["datasource_id"])
            for item in mappings["items"]
            if item["status"] == "included"
        ] == [(catalog.id, datasource)]
        quality = http_api.call(
            "POST /application/data-quality/scan-jobs",
            expected=202,
            json={"catalog_name": "main"},
        ).json()
        run = db.get_one(SourceSystemSyncRun, quality["id"])
        assert run.source_system_id == soda.id and run.status == "queued"
        assert (
            run.scope_json["application_id"]
            == http_api.credentials["all"].application_id
        )
        read = http_api.call(
            "GET /application/data-quality/scan-jobs/{run_id}",
            path=f"/application/data-quality/scan-jobs/{run.id}",
        ).json()
        assert read["status"] == run.status and read["datasource_id"] == datasource
    http_api.complete(OPERATIONS)
