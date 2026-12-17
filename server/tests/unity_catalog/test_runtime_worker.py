"""Real queue, scope, PostgreSQL evidence and checkpoints with controlled provider HTTP."""

import json
from datetime import UTC, datetime, timedelta

import httpx2 as httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from app.core.credentials import encrypt_password
from app.source_systems.model import SourceSystemConnection
from app.unity_catalog.runtime_model import (
    RuntimeLineageCheckpoint,
    RuntimeLineageWindow,
)
from tests.connectors.unity_catalog.test_unity_catalog_views_mysql import configure
from tests.connectors.unity_catalog.test_unity_identity_mysql import assets, item, scan
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.unity_catalog.test_runtime_sql import succeeded


@pytest.fixture
def runtime(world, monkeypatch):
    # Provider reads are controlled but all policies, worker fences, writes and migration upgrades are real.
    configure(world, namespace_exclusions=False)
    db, _, _, source, _ = world
    stored = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    stored.host, stored.port, stored.ssl_mode = (
        "sample.cloud.databricks.com",
        443,
        "verify_identity",
    )
    stored.encrypted_password = encrypt_password(SecretStr("synthetic-pat"))
    stored.connection_options_json = {
        "import_runtime_lineage": True,
        "sql_warehouse_id": "warehouse-1",
    }
    db.commit()
    state = {
        "fail": False,
        "empty": False,
        "truncated": False,
        "requests": [],
        "event": (datetime.now(UTC) - timedelta(minutes=6)).isoformat(),
    }
    original = httpx.Client

    def handler(request):
        # Metadata and SQL keep separate endpoints even when they share workspace credentials.
        path = request.url.path
        state["requests"].append((request.method, path))
        if path == "/api/2.0/sql/statements":
            body = json.loads(request.content)
            assert body["warehouse_id"] == "warehouse-1"
            if state["fail"]:
                return httpx.Response(403, json={"private": "must-not-leak"})
            rows = (
                []
                if state["empty"]
                else [
                    [
                        "main",
                        "sales",
                        "first",
                        "main",
                        "sales",
                        "report",
                        state["event"],
                    ]
                ]
                * 2
            )
            return httpx.Response(
                200, json=succeeded(rows, chunks=1, truncated=state["truncated"])
            )
        if path.endswith("/cancel"):
            return httpx.Response(200, json={})
        if "/entity-tag-assignments/" in path:
            # The fixture has no direct source Tags for its observed Assets.
            data = {"tag_assignments": []}
        elif path.endswith("/catalogs"):
            data = {"catalogs": [{"name": "main", "id": "main"}]}
        elif path.endswith("/schemas"):
            data = {"schemas": [{"name": "sales", "id": "sales"}]}
        elif path.endswith("/tables"):
            data = {
                "tables": [
                    item(),
                    item("report", "B", "VIEW", dependencies=("main.sales.first",)),
                ]
            }
        elif path == "/api/2.1/unity-catalog/tables/main.sales.first":
            # Columns require a successful exact detail receipt; table listing alone proves only BROWSE access.
            data = item()
        elif path == "/api/2.1/unity-catalog/tables/main.sales.report":
            data = item("report", "B", "VIEW", dependencies=("main.sales.first",))
        else:
            return httpx.Response(404, json={})
        return httpx.Response(200, json=data)

    def transport(*args, **kwargs):
        # Retain the production HTTP client behavior, replacing only the remote transport.
        kwargs["transport"] = httpx.MockTransport(handler)
        return original(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", transport)
    return state


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_metadata_scan_never_collects_lineage_even_when_enabled(
    world, runtime, monkeypatch, mode
):
    # Metadata discovery cannot silently start the independent lineage workflow.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    result = scan(world)
    assert result.status in {"succeeded", "partially_succeeded"}, result.error_message
    assert result.lineage_result is None
    if mode == "staged":
        from app.unity_catalog.sync.staging_model import StagedDiscovery

        # Skipping standalone lineage must still satisfy the durable metadata finalization ledger.
        assert world[0].get_one(StagedDiscovery, result.id).lineage_done
    assert result.runtime_lineage_result is None
    assert assets(world)
    assert not any("/sql/" in path for _, path in runtime["requests"])
    db = world[0]
    assert db.scalar(select(func.count()).select_from(RuntimeLineageCheckpoint)) == 0
    assert db.scalar(select(func.count()).select_from(RuntimeLineageWindow)) == 0


@pytest.mark.parametrize("declared", [False, True])
def test_runtime_off_makes_zero_sql_requests(world, runtime, declared):
    # REST-only and declared-only scans never require SQL warehouse access.
    db, _, _, source, _ = world
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    connection.connection_options_json = {}
    source.import_lineage = declared
    db.commit()
    result = scan(world)
    assert result.runtime_lineage_result is None
    assert not any("/sql/" in path for _, path in runtime["requests"])


def test_rest_checks_and_immediate_listing_never_submit_sql(world, runtime):
    # Enabling optional runtime collection must not change REST setup or queue-independent name listing.
    from app.source_systems.operations_service import (
        test_source_connection as rest_test,
    )
    from app.unity_catalog.catalog_discovery import discover_catalogs

    db, _, actor, source, _ = world
    assert rest_test(source.id, db, actor).success
    result = discover_catalogs(source.id, db, actor)
    assert result.status == "succeeded"
    assert not any("/sql/" in path for _, path in runtime["requests"])
