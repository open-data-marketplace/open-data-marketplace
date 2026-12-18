"""Protect the domain inventory endpoint independently of database availability."""

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.domains.statistics import (
    DomainStatisticsCounts,
    DomainStatisticsOverview,
    read_domain_statistics,
)
from app.main import app
from app.users.model import User


def test_inventory_requires_admin_before_querying():
    # Non-administrators cannot infer private catalogue inventory through aggregate counts.
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        read_domain_statistics(db, User(id=7, role="guest"))
    assert error.value.status_code == 403
    db.execute.assert_not_called()


@pytest.mark.parametrize(
    "path", ["/admin/domain-statistics", "/admin/domain-statistics/7"]
)
def test_inventory_endpoint_requires_session(path):
    # A bearer credential alone cannot enter browser-session administration endpoints.
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        response = TestClient(app).get(
            path, headers={"Authorization": "Bearer invalid"}
        )
        assert response.status_code == 401
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("role, expected", [("admin", 200), ("guest", 403)])
def test_inventory_endpoint_contract(role, expected):
    # The route documents the same structured inventory returned to the settings panel.
    counts = DomainStatisticsCounts(
        users=0,
        data_products=0,
        use_cases=0,
        glossaries=0,
        business_terms=0,
        data_use_contracts=0,
    )
    snapshot = DomainStatisticsOverview(
        checked_at=datetime.now(UTC), totals=counts, domains=[]
    )
    db = MagicMock()
    db.execute.return_value.all.return_value = []
    db.execute.return_value.__iter__.return_value = iter([])
    db.scalar.return_value = 0
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: User(id=7, role=role)
    try:
        response = TestClient(app).get("/admin/domain-statistics")
        assert response.status_code == expected
        if expected == 200:
            assert response.json()["totals"] == snapshot.totals.model_dump()
            assert response.json()["domains"] == []
            assert "checked_at" in response.json()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "role, row, expected",
    [
        ("guest", (1, 2, 3), 403),
        ("admin", None, 404),
        ("admin", (0, 2, 3), 200),
    ],
)
def test_domain_editor_inventory(role, row, expected):
    # Only an administrator can distinguish an empty Domain from a missing one.
    db = MagicMock()
    db.execute.return_value.one_or_none.return_value = row
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: User(id=7, role=role)
    try:
        response = TestClient(app).get("/admin/domain-statistics/42")
        assert response.status_code == expected
        if expected == 403:
            db.execute.assert_not_called()
        else:
            db.execute.assert_called_once()
        if expected == 200:
            assert response.json() == {
                "data_products": 0,
                "use_cases": 2,
                "business_terms": 3,
            }
    finally:
        app.dependency_overrides.clear()
