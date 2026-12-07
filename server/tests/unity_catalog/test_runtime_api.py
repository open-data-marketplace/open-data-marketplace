"""Runtime setup tests enforce real Source authorization and write-only credential reuse."""

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.model import SourceSystemConnection
from app.unity_catalog.runtime_sql import RuntimeSqlClient
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.unity_catalog.test_runtime_worker import runtime as runtime


def test_saved_draft_and_new_credentials_are_authorized_and_write_only(
    world, runtime, monkeypatch
):
    # API handlers use the real connection schema/permissions and never send PATs back to callers.
    db, _, admin, source, _ = world
    stored = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    requests = []

    def query(client, start, end=None, *, kind="table"):
        # SQL tests end the repository transaction before contacting the provider.
        assert not db.in_transaction()
        requests.append(client.client.headers["Authorization"])
        return []

    monkeypatch.setattr(RuntimeSqlClient, "query", query)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        client = TestClient(app)
        prefix = f"/api/source-systems/{source.id}/connection/runtime-lineage"
        response = client.post(prefix + "/test", headers={"X-Marketplace-CSRF": "1"})
        assert response.status_code == 200, response.text
        assert response.json()["code"] == "empty"
        assert "synthetic" not in response.text and "password" not in response.text
        payload = {
            "connector_type": "unity_catalog",
            "host": stored.host,
            "port": 443,
            "is_enabled": True,
            "connection_options_json": stored.connection_options_json,
        }
        # Round-trip runtime options through the real connection API and PostgreSQL, preserving the PAT.
        response = client.put(
            f"/api/source-systems/{source.id}/connection",
            json=payload,
            headers={"X-Marketplace-CSRF": "1"},
        )
        assert response.status_code == 200, response.text
        response = client.get(f"/api/source-systems/{source.id}/connection")
        assert response.status_code == 200, response.text
        assert (
            response.json()["connection_options_json"]["import_runtime_lineage"] is True
        )
        assert (
            response.json()["connection_options_json"]["sql_warehouse_id"]
            == "warehouse-1"
        )
        assert "synthetic-pat" not in response.text
        assert "password" not in response.json()
        response = client.post(
            prefix + "/test-draft", json=payload, headers={"X-Marketplace-CSRF": "1"}
        )
        assert response.status_code == 200, response.text
        assert requests == ["Bearer synthetic-pat"] * 4
        # Destination changes require an explicit credential before either transport or persistence.
        connection_url = f"/api/source-systems/{source.id}/connection"
        changed = {**payload, "host": "replacement.cloud.databricks.com"}
        for path in (prefix + "/test-draft", connection_url + "/test-draft"):
            response = client.post(
                path, json=changed, headers={"X-Marketplace-CSRF": "1"}
            )
            assert response.status_code == 422, response.text
            assert "requires a new credential" in response.json()["detail"]
        response = client.put(
            connection_url, json=changed, headers={"X-Marketplace-CSRF": "1"}
        )
        assert response.status_code == 422
        response = client.patch(
            connection_url, json={"port": 444}, headers={"X-Marketplace-CSRF": "1"}
        )
        assert response.status_code == 422
        assert stored.host == payload["host"]
        assert stored.port == 443
        assert requests == ["Bearer synthetic-pat"] * 4
        response = client.post(
            "/api/source-systems/connection/runtime-lineage/test",
            json={**payload, "password": "replacement-fixture"},
            headers={"X-Marketplace-CSRF": "1"},
        )
        assert response.status_code == 200, response.text
        assert requests[-1] == "Bearer replacement-fixture"
        # Runtime is optional, but an enabled request missing its warehouse is rejected before any SQL.
        response = client.post(
            prefix + "/test-draft",
            json={
                **payload,
                "connection_options_json": {"import_runtime_lineage": True},
            },
            headers={"X-Marketplace-CSRF": "1"},
        )
        assert response.status_code == 422
        assert len(requests) == 6
        admin.role = "guest"
        db.commit()
        response = client.post(prefix + "/test", headers={"X-Marketplace-CSRF": "1"})
        assert response.status_code == 403
        assert len(requests) == 6
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
