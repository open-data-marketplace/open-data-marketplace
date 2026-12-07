"""Unity setup variants preserve one adapter and require native warehouse access on saved connections."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.connectors import create_default_registry
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.model import SourceSystemConnection
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.unity_catalog.test_runtime_worker import runtime as runtime
from tests.unity_catalog.test_sql_warehouse_worker import setup_sql


def test_unity_variants_share_adapter_with_distinct_labels():
    # Setup offers a genuine native variant without a competing identity or persistence implementation.
    registry = create_default_registry()
    rest = registry.configuration("unity_catalog")
    native = registry.configuration("databricks_unity_catalog")
    assert rest and native
    assert rest.code == native.code == "unity_catalog"
    assert rest.name == "Unity Catalog (REST)"
    assert native.name == "Unity Catalog Databricks-native"
    assert [(item.value, item.label) for item in rest.source_type_choices] == [
        ("unity_catalog", "Unity Catalog (REST)"),
        ("databricks_unity_catalog", "Unity Catalog Databricks-native"),
    ]


def test_native_cannot_save_without_warehouse_or_disable_enrichment(
    world, runtime, monkeypatch
):
    # API callers cannot bypass mandatory native SQL access by switching its optional REST settings off.
    db, source, _ = setup_sql(world, monkeypatch)
    source.source_type = "databricks_unity_catalog"
    db.commit()
    stored = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    actor = world[2]
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    try:
        client = TestClient(app)
        url = f"/api/source-systems/{source.id}/connection"
        data = {
            "connector_type": "unity_catalog",
            "host": stored.host,
            "port": 443,
            "is_enabled": True,
            "connection_options_json": {
                **stored.connection_options_json,
                "sql_enrichment_enabled": False,
                "import_runtime_lineage": False,
                "sql_warehouse_id": None,
            },
        }
        for method in ("put", "patch"):
            response = getattr(client, method)(
                url, json=data, headers={"X-Marketplace-CSRF": "1"}
            )
            assert response.status_code == 422, response.text
            assert "requires SQL Warehouse" in response.text
        response = client.get(url)
        assert (
            response.json()["connection_options_json"]["sql_warehouse_id"]
            == "warehouse-1"
        )
        assert (
            response.json()["connection_options_json"]["sql_enrichment_enabled"] is True
        )
        assert "synthetic-pat" not in response.text
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


def test_sql_enabled_draft_connection_requires_real_sql_execution(
    world, runtime, monkeypatch
):
    # Successful REST metadata access alone cannot certify the mandatory native SQL warehouse.
    from app.source_systems import operations_service
    from app.source_systems.schemas import SourceSystemConnectionTest
    from app.unity_catalog.sql_warehouse.client import (
        DatabricksSqlClient,
        DatabricksSqlError,
    )

    db, source, calls = setup_sql(world, monkeypatch)
    actor = world[2]
    data = SourceSystemConnectionTest.model_validate(
        {
            "connector_type": "unity_catalog",
            "host": "sample.cloud.databricks.com",
            "port": 443,
            "password": "synthetic-only",
            "connection_options_json": {
                "protocol": "https",
                "authentication": "bearer",
                "sql_enrichment_enabled": True,
                "sql_warehouse_id": "warehouse-1",
            },
        }
    )
    result = operations_service.test_draft_connection(data, actor, db)
    assert result.success
    assert any("current_user()" in statement for statement in calls)

    def denied(client, statement, *args, **kwargs):
        # Failure messages are controlled guidance, never provider SQL text or private response bodies.
        raise DatabricksSqlError("permission_denied")

    monkeypatch.setattr(DatabricksSqlClient, "execute", denied)
    result = operations_service.test_draft_connection(data, actor, db)
    assert not result.success
    assert result.error_code == "permission_denied"
    assert "CAN USE" in (result.sanitized_message or "")


@pytest.mark.parametrize(
    ("case", "requested", "expected", "error"),
    [
        ("one", None, "warehouse-1", None),
        ("two", None, "warehouse-1", None),
        ("two", "warehouse-2", "warehouse-2", None),
        ("two", "old-warehouse", "warehouse-1", None),
        ("saved", "warehouse-2", "warehouse-2", None),
        ("empty", None, None, None),
        ("denied", None, "warehouse-1", "permission_denied"),
        ("rest-one", None, "warehouse-1", None),
        ("rest-saved", None, "warehouse-1", None),
        ("rest-empty", None, None, None),
        ("rest-denied", None, None, None),
    ],
)
def test_unity_draft_discovers_warehouses_with_the_required_or_optional_behavior(
    world, monkeypatch, case, requested, expected, error
):
    # Exercise the authorized HTTP endpoint with paginated provider replies and real connector routing.
    import httpx2 as httpx

    from app.unity_catalog.sql_warehouse.client import (
        DatabricksSqlClient,
        DatabricksSqlError,
    )

    requests = []
    executions = []
    paginated = case in {"two", "saved"}
    native = not case.startswith("rest-")
    saved = case in {"saved", "rest-saved"}
    client_factory = httpx.Client

    def handle(request):
        token = "fixture" if saved else "synthetic-only"
        assert request.headers["Authorization"] == f"Bearer {token}"
        requests.append((request.method, request.url.path))
        if request.url.path.endswith("/catalogs"):
            return httpx.Response(200, json={"catalogs": [{"name": "main"}]})
        assert request.url.path == "/api/2.0/sql/warehouses"
        assert request.method == "GET"
        if case in {"empty", "rest-empty"}:
            return httpx.Response(200, json={})
        if case == "rest-denied":
            return httpx.Response(403, json={"private": "private-provider-message"})
        if request.url.params.get("page_token"):
            assert request.url.params["page_token"] == "continued"
            return httpx.Response(
                200,
                json={
                    "warehouses": [
                        {"id": "warehouse-2", "name": "Other", "state": "RUNNING"},
                    ]
                },
            )
        payload: dict[str, object] = {
            "warehouses": [
                {
                    "id": "warehouse-1",
                    "name": "Starter",
                    "state": "STOPPED",
                    "jdbc_url": "private-connection-detail",
                    "creator_name": "private-owner",
                },
            ]
        }
        if paginated:
            payload["next_page_token"] = "continued"
        return httpx.Response(200, json=payload)

    def transport(*args, **kwargs):
        return client_factory(
            *args, **{**kwargs, "transport": httpx.MockTransport(handle)}
        )

    def execute(client, statement, *args, **kwargs):
        assert "current_user()" in statement
        executions.append(client.warehouse)
        if error:
            raise DatabricksSqlError(error)
        return [
            {
                "current_user": "synthetic",
                "current_catalog": "main",
                "current_schema": "sales",
            }
        ]

    monkeypatch.setattr(httpx, "Client", transport)
    monkeypatch.setattr(DatabricksSqlClient, "execute", execute)
    db, _, actor, source, _ = world
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: actor)
    url = "/api/source-systems/connection/test"
    body = {
        "connector_type": "unity_catalog",
        "host": "sample.cloud.databricks.com",
        "port": 443,
        "connection_options_json": {"sql_warehouse_id": requested},
    }
    if saved:
        # Editing an existing Source reuses its encrypted token and leaves the saved choice intact.
        source.source_type = "databricks_unity_catalog" if native else "unity_catalog"
        stored = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == source.id
            )
        )
        assert stored is not None
        stored.connector_type = "unity_catalog"
        stored.host = "sample.cloud.databricks.com"
        stored.port = 443
        stored.connection_options_json = {
            "sql_warehouse_id": "warehouse-1",
            "sql_enrichment_enabled": native,
        }
        db.commit()
        url = f"/api/source-systems/{source.id}/connection/test-draft"
    else:
        body["password"] = "synthetic-only"
    discovery = "required" if native else "optional"
    response = TestClient(app).post(
        f"{url}?warehouse_discovery={discovery}",
        json=body,
        headers={"X-Marketplace-CSRF": "1"},
    )
    if saved:
        assert stored.connection_options_json["sql_warehouse_id"] == "warehouse-1"
        assert stored.last_connection_test_at is None
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["success"] is (not native or (expected is not None and error is None))
    assert result["error_code"] == error
    assert result["selected_warehouse_id"] == expected
    assert executions == ([expected] if native and expected else [])
    expected_warehouses = (
        []
        if case in {"empty", "rest-empty", "rest-denied"}
        else [
            {"id": "warehouse-1", "name": "Starter", "state": "STOPPED"},
        ]
    )
    if paginated:
        expected_warehouses.append(
            {"id": "warehouse-2", "name": "Other", "state": "RUNNING"}
        )
    assert result["warehouses"] == expected_warehouses
    assert requests[0] == ("GET", "/api/2.1/unity-catalog/catalogs")
    assert "private-" not in response.text
    assert "synthetic-only" not in response.text
