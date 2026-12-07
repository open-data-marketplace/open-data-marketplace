"""Physical representation APIs enforce authentication and a single strictly typed selection."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.users.model import User


@pytest.mark.parametrize(
    "method,suffix", [("GET", ""), ("GET", "/options?layer=model"), ("PUT", "")]
)
def test_requires_authentication(method: str, suffix: str) -> None:
    # Selection context and writes are unavailable to anonymous catalogue visitors.
    db = MagicMock(spec=Session)
    app.dependency_overrides[get_db] = lambda: db
    try:
        response = TestClient(app).request(
            method,
            "/data-assets/30/logical-link" + suffix,
            json=dict(version="0" * 64, logical_concept_id=None)
            if method == "PUT"
            else None,
        )
        assert response.status_code == 401
        db.scalar.assert_not_called()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "changes",
    [
        {"logical_concept_id": [1, 2]},
        {"logical_concept_id": True},
        {"logical_concept_id": -1},
        {"logical_model_id": [3]},
        {"name": "import change"},
        {"version": "invalid"},
    ],
)
def test_strict_write_contract(changes: dict[str, object]) -> None:
    # Revision fields, arrays and coerced identifiers never enter mapping behavior.
    db = MagicMock(spec=Session)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: User(id=1, role="admin")
    try:
        response = TestClient(app).put(
            "/data-assets/30/logical-link",
            json=dict(version="0" * 64, logical_concept_id=None) | changes,
        )
        assert response.status_code == 422
        db.scalar.assert_not_called()
    finally:
        app.dependency_overrides.clear()
