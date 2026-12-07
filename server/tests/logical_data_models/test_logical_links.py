"""Layer-link APIs reject writable import fields and unauthenticated changes."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.users.model import User


@pytest.mark.parametrize("kind", ["entities", "attributes"])
@pytest.mark.parametrize(
    "method,suffix", [("GET", ""), ("GET", "/options?layer=business"), ("PUT", "")]
)
def test_link_endpoints_require_authentication(
    kind: str, method: str, suffix: str
) -> None:
    # An account-free reader never obtains selection options or mapping write authority.
    db = MagicMock(spec=Session)
    app.dependency_overrides[get_db] = lambda: db
    try:
        response = TestClient(app).request(
            method,
            f"/logical-data-models/3/{kind}/11/links{suffix}",
            json={"row_version": 1, "business_term_id": None, "asset_id": None}
            if method == "PUT"
            else None,
        )
        assert response.status_code == 401
        db.scalar.assert_not_called()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "payload",
    [
        {
            "row_version": 1,
            "business_term_id": None,
            "asset_id": None,
            "name": "Changed",
        },
        {"row_version": 1, "business_term_id": [1, 2], "asset_id": None},
        {"row_version": 1, "business_term_id": None, "asset_id": [1, 2]},
        {
            "row_version": 1,
            "business_term_id": None,
            "asset_id": None,
            "is_mandatory": False,
        },
        {"business_term_id": None, "asset_id": None},
        {"row_version": 1, "business_term_id": True, "asset_id": None},
        {"row_version": 0, "business_term_id": None, "asset_id": None},
        {"row_version": 1, "business_term_id": None},
    ],
)
def test_link_write_contract_rejects_import_fields_and_multiple_targets(
    payload: dict[str, object],
) -> None:
    # Two single IDs and the reviewed version are the whole writable surface.
    db = MagicMock(spec=Session)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: User(id=1, role="admin")
    try:
        assert (
            TestClient(app)
            .put("/logical-data-models/3/entities/11/links", json=payload)
            .status_code
            == 422
        )
        db.scalar.assert_not_called()
    finally:
        app.dependency_overrides.clear()
