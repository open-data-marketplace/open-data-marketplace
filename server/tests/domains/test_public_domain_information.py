"""Anonymous domain navigation and stewardship stay read-only and visibility-scoped."""

from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.database.session import get_db
from app.domains.model import Domain
from app.main import app
from app.users.model import User


@pytest.fixture
def public_domain(monkeypatch):
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    domain = Domain(
        id=10,
        name="Belgium",
        description="Belgian data",
        functional_owner_id=1,
        parent_domain_id=9,
        icon=None,
    )
    owner = User(
        id=1,
        username="owner",
        firstname="Domain",
        lastname="Owner",
        email="owner@example.test",
        password="NOT_PUBLIC",
    )
    db = MagicMock()
    db.get.side_effect = lambda model, identity, **_kwargs: {
        (Domain, 10): domain,
        (User, 1): owner,
    }.get((model, identity))
    db.scalar.return_value = 10
    db.scalars.return_value = [domain]
    db.execute.return_value.all.return_value = []
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db
    try:
        yield TestClient(app), db
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


@pytest.mark.parametrize("parent_visible", [True, False])
def test_public_domain_hierarchy_preserves_only_readable_parents(
    public_domain, parent_visible
):
    # Both detail and listing must support child navigation without disclosing hidden parents.
    client, db = public_domain
    db.scalar.side_effect = lambda statement: (
        (9 if parent_visible else None)
        if statement.compile().params.get("id_1") == 9
        else 10
    )
    for path in ["/api/public/domains/10", "/api/public/domains"]:
        response = client.get(path)
        assert response.status_code == 200, response.text
        row = (
            response.json()[0] if isinstance(response.json(), list) else response.json()
        )
        assert row["parent_domain_id"] == (9 if parent_visible else None)


@pytest.mark.parametrize("role", ["steward", "lead_data_steward"])
def test_anonymous_domain_stewards_are_read_only(public_domain, role):
    # Public contacts use the existing roster contract, never a synthetic account or management grant.
    client, db = public_domain
    db.execute.return_value.all.return_value = [
        (
            MagicMock(id=5, role=role, created_at=datetime(2026, 10, 1)),
            User(
                id=2,
                username="steward",
                firstname="Data",
                lastname="Steward",
                email="steward@example.test",
                password="NOT_PUBLIC",
            ),
        )
    ]
    response = client.get("/api/public/domains/10/stewards")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "domain_owner": {
            "id": 1,
            "display_name": "Domain Owner",
            "email": "",
        },
        "assignments": [
            {
                "id": 5,
                "role": "DATA_STEWARD" if role == "steward" else "LEAD_DATA_STEWARD",
                "created_at": "2026-10-01T00:00:00",
                "user": {
                    "id": 2,
                    "display_name": "Data Steward",
                    "email": "",
                },
            }
        ],
        "permissions": {"can_manage_stewards": False},
    }
    db.commit.assert_not_called()
    for method, path in [
        ("POST", "/api/domains/10/stewards"),
        ("DELETE", "/api/domains/10/stewards/5"),
        ("GET", "/api/domains/10/stewards/candidates"),
    ]:
        assert client.request(method, path).status_code == 401


def test_public_stewards_require_visible_domain(public_domain):
    # Missing and undiscoverable domains must not expose their roster.
    client, db = public_domain
    db.scalar.return_value = None
    assert client.get("/api/public/domains/10/stewards").status_code == 404
    db.execute.assert_not_called()


def test_private_mode_blocks_anonymous_domain_stewards(public_domain, monkeypatch):
    # The same public route closes before any domain lookup in a private deployment.
    client, db = public_domain
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
    assert client.get("/api/public/domains/10/stewards").status_code == 401
    db.execute.assert_not_called()
