"""Public quality reads preserve deployment gates and authenticated management."""

import pytest
from fastapi.testclient import TestClient

from app.main import app

READ_PATHS = [
    "/data-quality/overview",
    "/data-quality/trend",
    "/data-quality/summary",
    "/data-quality/domains/overview",
    "/data-quality/products/1/assessment",
    "/data-quality/assets/1/assessment",
    "/data-quality/assets/1/history",
    "/data-quality/assets/1/score-details",
    "/assets/1/data-quality",
    "/assets/1/data-quality/aggregate",
    "/data-quality/checks",
    "/data-quality/checks?asset_id=1&include_descendants=true&check_level=column",
    "/data-quality/datasets",
    "/data-quality/datasets/owners",
    "/data-quality/checks/trends?check_ids=1",
    "/data-quality/checks/trends?check_ids=1&recent_limit=8",
    "/data-quality/checks/1",
    "/data-quality/checks/1/results",
    "/data-quality/results/1",
    "/data-quality/executions",
    "/data-quality/executions?asset_id=1&include_descendants=true",
    "/data-quality/trend?asset_id=1&include_descendants=true",
    "/data-quality/executions/1",
]


@pytest.mark.parametrize("prefix", ["/api", "/api/public"])
def test_private_quality_reads_require_sign_in(monkeypatch, prefix):
    # Both URL families honor private deployments before reading any quality records.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
    client = TestClient(app)
    for path in READ_PATHS:
        assert client.get(f"{prefix}{path}").status_code == 401, path


@pytest.mark.parametrize("prefix", ["/api", "/api/public"])
@pytest.mark.parametrize("credential", ["cookie", "bearer"])
def test_public_quality_rejects_invalid_credentials(monkeypatch, prefix, credential):
    # Invalid credentials must not become anonymous catalogue authority.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    client = TestClient(app)
    if credential == "cookie":
        client.cookies.set("marketplace_session", "invalid")
    else:
        client.headers["Authorization"] = "Bearer invalid"
    for path in READ_PATHS:
        assert client.get(f"{prefix}{path}").status_code == 401, path


def test_anonymous_quality_management_stays_protected(monkeypatch):
    # Making evidence public never grants check management or ingestion.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    for method, path in [
        ("POST", "/data-quality/checks"),
        ("PATCH", "/data-quality/checks/1"),
        ("DELETE", "/data-quality/checks/1"),
        ("POST", "/data-quality/executions"),
        ("PATCH", "/data-quality/executions/1"),
    ]:
        assert client.request(method, f"/api{path}", json={}).status_code == 401
        assert client.request(method, f"/api/public{path}", json={}).status_code == 405


@pytest.mark.parametrize("prefix", ["/api", "/api/public"])
def test_guest_quality_results_omit_provider_payload(monkeypatch, prefix):
    # The same result exposes a safe status to guests and retains detail for signed-in users.
    from datetime import UTC, datetime

    from app.core.dependencies import get_optional_user
    from app.data_quality import service
    from app.data_quality.schemas import DataQualityResultRead
    from app.users.model import User

    record = DataQualityResultRead(
        id=1,
        check_id=2,
        execution_id=3,
        outcome="pass",
        record_status="current",
        measured_value=None,
        measured_value_json={"internal": "fixture"},
        threshold_json={"private": "fixture"},
        message="internal diagnostic",
        executed_at=datetime.now(UTC),
        created_at=datetime.now(UTC),
        external_result_id="provider-result",
        execution_reference="internal execution",
    )
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    monkeypatch.setattr(service, "read_result", lambda *_: record)
    client = TestClient(app)
    path = f"{prefix}/data-quality/results/1"
    guest = client.get(path)
    assert guest.status_code == 200
    assert set(guest.json()) == {
        "id",
        "check_id",
        "outcome",
        "record_status",
        "executed_at",
    }
    monkeypatch.setitem(app.dependency_overrides, get_optional_user, lambda: User(id=1))
    signed_in = client.get(path)
    assert signed_in.status_code == 200
    assert signed_in.json()["external_result_id"] == "provider-result"
