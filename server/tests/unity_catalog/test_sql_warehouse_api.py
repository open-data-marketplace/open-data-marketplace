"""SQL endpoints keep saved credentials write-only and require Source management authority."""

from fastapi.testclient import TestClient

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.unity_catalog.test_runtime_worker import runtime as runtime
from tests.unity_catalog.test_sql_warehouse_worker import setup_sql


def test_saved_test_and_enqueue_permissions(world, runtime, monkeypatch):
    # Real HTTP contracts reuse encrypted credentials and durable jobs; only provider SQL is controlled.
    db, source, _ = setup_sql(world, monkeypatch)
    actor = world[2]
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    try:
        client = TestClient(app)
        prefix = f"/api/source-systems/{source.id}/sql-warehouse"
        response = client.post(prefix + "/test", headers={"X-Marketplace-CSRF": "1"})
        assert response.status_code == 200, response.text
        assert response.json()["success"] is True
        assert "synthetic-pat" not in response.text
        queued = client.post(prefix + "/extract", headers={"X-Marketplace-CSRF": "1"})
        assert queued.status_code == 202, queued.text
        assert queued.json()["job_kind"] == "sql_enrichment"
        assert "password" not in queued.json()
        actor.role = "guest"
        db.commit()
        assert (
            client.post(
                prefix + "/test", headers={"X-Marketplace-CSRF": "1"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                prefix + "/extract", headers={"X-Marketplace-CSRF": "1"}
            ).status_code
            == 403
        )
        assert client.get(prefix + "/audit").status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
