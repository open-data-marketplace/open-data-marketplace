"""Anonymous readers can inspect Use Case benefits without gaining editing authority."""

from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.business_values.model import BusinessValue
from app.business_values.schemas import BusinessValueResponse
from app.core.database.session import get_db
from app.main import app
from tests.business_values.test_business_values import PAYLOAD


@pytest.fixture
def public_benefits(monkeypatch):
    # Exercise public access and response validation without touching development records.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    value = BusinessValue(
        **PAYLOAD,
        id=3,
        use_case_id=15,
        row_version=1,
        created_at=datetime(2026, 10, 29),
        updated_at=datetime(2026, 10, 29),
    )
    db = MagicMock()
    db.scalar.return_value = 15
    db.scalars.return_value = [value]
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db
    try:
        yield TestClient(app), db, value
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


@pytest.mark.parametrize("prefix", ["/public", "/api/public"])
def test_public_benefits_preserve_contract_and_parent_scope(public_benefits, prefix):
    # Public benefits retain exact estimates and are scoped and ordered like signed-in reads.
    client, db, value = public_benefits
    response = client.get(f"{prefix}/use-cases/15/business-values")
    assert response.status_code == 200, response.text
    assert response.json() == [
        BusinessValueResponse.model_validate(value).model_dump(mode="json")
    ]
    assert response.json()[0]["estimated_value"] == "1234.50"
    assert response.headers["cache-control"] == "no-store"
    sql = str(
        db.scalars.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "business_value.use_case_id = 15" in sql
    assert "ORDER BY business_value.id" in sql


def test_public_benefits_distinguish_empty_and_missing_use_cases(public_benefits):
    # Existing Use Cases can have no benefits; missing parents must not look like empty lists.
    client, db, _ = public_benefits
    path = "/api/public/use-cases/15/business-values"
    db.scalars.return_value = []
    assert client.get(path).json() == []
    db.scalar.return_value = None
    db.scalars.reset_mock()
    response = client.get(path)
    assert response.status_code == 404
    assert response.json() == {"detail": "Public metadata not found"}
    db.scalars.assert_not_called()


def test_private_deployments_still_require_sign_in(public_benefits, monkeypatch):
    # Public-safe responses must still obey the deployment's private access setting.
    client, db, _ = public_benefits
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
    response = client.get("/api/public/use-cases/15/business-values")
    assert response.status_code == 401
    db.scalar.assert_not_called()
    db.scalars.assert_not_called()


def test_public_benefits_do_not_enable_writes_or_suggestions(public_benefits):
    # Reading benefits never grants authoring, deletion or provider access to anonymous visitors.
    client, _, _ = public_benefits
    parent = "/api/use-cases/15/business-values"
    for method, path, body in [
        ("POST", parent, PAYLOAD),
        ("PATCH", "/api/business-values/3", {"name": "Changed"}),
        ("DELETE", "/api/business-values/3", None),
        ("POST", f"{parent}/suggest", {"prompt": "Suggest benefits"}),
    ]:
        assert client.request(method, path, json=body).status_code == 401
    assert client.post("/api/public/use-cases/15/business-values").status_code == 405
