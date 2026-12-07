"""Public application context exposes direct source identities and totals, not configuration."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.application_domains.model import ApplicationDomain
from app.core.database.session import get_db
from app.main import app
from app.source_systems.model import SourceSystem


@pytest.fixture
def public_sources(monkeypatch):
    # Exercise the real anonymous gate and DTOs without connecting to an application database.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    domain = ApplicationDomain(
        id=10,
        name="Insurance",
        description="Insurance applications",
        application_domain_owner_id=1,
        parent_application_domain_id=None,
    )
    source = SourceSystem(
        id=3,
        code="internal_code",
        name="Policy platform",
        source_type="mysql",
        is_active=False,
        application_domain_id=10,
        external_url="https://internal.example",
    )
    db = MagicMock()
    db.get.side_effect = lambda model, identity: (
        domain if model is ApplicationDomain and identity == 10 else None
    )
    db.execute.return_value.all.return_value = [(domain, 3)]
    db.scalars.return_value.all.return_value = [source]
    db.scalar.return_value = 3
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db
    try:
        yield TestClient(app), db
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_public_domain_totals_use_direct_grouped_associations(public_sources):
    # Paginated overview counts include inactive sources but never expose their private metadata.
    client, db = public_sources
    response = client.get("/api/public/application-domains?offset=2&limit=5")
    assert response.status_code == 200, response.text
    assert response.json()[0]["source_system_count"] == 3
    sql = str(
        db.execute.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "GROUP BY source_system.application_domain_id" in sql
    assert "LIMIT 5 OFFSET 2" in sql
    assert "is_active" not in sql
    detail = client.get("/api/public/application-domains/10")
    assert detail.status_code == 200, detail.text
    assert detail.json()["source_system_count"] == 3
    assert client.get("/api/public/application-domains/99").status_code == 404


def test_public_source_list_is_scoped_bounded_and_safe(public_sources):
    # Only catalogue identity fields are serialized; credentials and operational settings stay private.
    client, db = public_sources
    response = client.get(
        "/api/public/application-domains/10/source-systems?offset=1&limit=2"
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "items": [
            {
                "id": 3,
                "name": "Policy platform",
                "source_type": "mysql",
                "is_active": False,
            }
        ],
        "total": 3,
    }
    sql = str(
        db.scalars.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "source_system.application_domain_id = 10" in sql
    assert "ORDER BY source_system.name, source_system.id" in sql
    assert "LIMIT 2 OFFSET 1" in sql
    assert (
        client.get("/api/public/application-domains/99/source-systems").status_code
        == 404
    )
    for path in ["/api/source-systems/3", "/api/source-systems/3/connection"]:
        assert client.get(path).status_code == 401
    for query in ["offset=-1", "limit=0", "limit=101"]:
        assert (
            client.get(
                f"/api/public/application-domains/10/source-systems?{query}"
            ).status_code
            == 422
        )


def test_empty_totals_and_private_deployment(public_sources, monkeypatch):
    # Zero is a real aggregate; private deployments still require authentication for every public read.
    client, db = public_sources
    db.execute.return_value.all.return_value = [(db.get(ApplicationDomain, 10), 0)]
    assert (
        client.get("/api/public/application-domains").json()[0]["source_system_count"]
        == 0
    )
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
    assert (
        client.get("/api/public/application-domains/10/source-systems").status_code
        == 401
    )


def test_public_explorer_sources_are_safe_paginated_and_include_association(
    public_sources,
):
    # The global graph read returns identity and saved placement, never connector configuration.
    client, db = public_sources
    response = client.get(
        "/api/public/application-domain-explorer/sources?offset=1&limit=2"
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "items": [
            {
                "id": 3,
                "name": "Policy platform",
                "source_type": "mysql",
                "is_active": False,
                "application_domain_id": 10,
            }
        ],
        "total": 3,
    }
    sql = str(
        db.scalars.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "ORDER BY source_system.name, source_system.id" in sql
    assert "LIMIT 2 OFFSET 1" in sql
    assert "WHERE" not in sql
    for query in ["offset=-1", "limit=0", "limit=101"]:
        assert (
            client.get(
                f"/api/public/application-domain-explorer/sources?{query}"
            ).status_code
            == 422
        )


def test_public_explorer_source_detail_and_private_gate(public_sources, monkeypatch):
    # Public source navigation has the same minimal projection, including an unassigned identity.
    client, db = public_sources
    source = db.scalars.return_value.all.return_value[0]
    source.application_domain_id = None
    db.get.side_effect = lambda model, identity: (
        source if model is SourceSystem and identity == 3 else None
    )
    response = client.get("/api/public/source-systems/3")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "id": 3,
        "name": "Policy platform",
        "source_type": "mysql",
        "is_active": False,
        "application_domain_id": None,
    }
    assert client.get("/api/public/source-systems/99").status_code == 404
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
    assert client.get("/api/public/source-systems/3").status_code == 401
    assert (
        client.get("/api/public/application-domain-explorer/sources").status_code == 401
    )
