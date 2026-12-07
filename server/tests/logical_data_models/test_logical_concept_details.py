"""HTTP detail boundaries reject unauthenticated, invalid and hidden identities."""

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.logical_data_models import detail_service
from app.logical_data_models.model import LogicalDataModel
from app.main import app
from app.users.model import User


@pytest.mark.parametrize("kind", ["entities", "attributes"])
def test_detail_requires_authentication(kind: str) -> None:
    # Catalogue details never turn logical-model browsing into anonymous access.
    db = MagicMock(spec=Session)
    app.dependency_overrides[get_db] = lambda: db
    try:
        response = TestClient(app).get(f"/logical-data-models/3/{kind}/11")
        assert response.status_code == 401
        db.scalar.assert_not_called()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("attribute", [True, False])
@pytest.mark.parametrize("missing_model", [True, False])
def test_hidden_ancestry_stops_before_reading_context_or_mappings(
    attribute: bool, missing_model: bool
) -> None:
    # A wrong-model, draft or missing concept is indistinguishable to the detail reader.
    db = MagicMock(spec=Session)
    db.scalar.side_effect = [None] if missing_model else [LogicalDataModel(id=3), None]
    with pytest.raises(HTTPException) as error:
        detail_service.read_concept(
            db,
            User(id=1),
            3,
            11,
            attribute=attribute,
            business_offset=0,
            physical_offset=0,
        )
    assert error.value.status_code == 404
    db.execute.assert_not_called()
    db.get.assert_not_called()


@pytest.mark.parametrize(
    "path",
    [
        "/logical-data-models/0/entities/11",
        "/logical-data-models/3/attributes/0",
        "/logical-data-models/3/entities/11?business_offset=-1",
        "/logical-data-models/3/attributes/11?physical_offset=-1",
    ],
)
def test_detail_rejects_invalid_identity_and_paging_before_service(path: str) -> None:
    # Read contracts accept positive catalogue identities and nonnegative offsets only.
    db = MagicMock(spec=Session)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: User(id=1, role="guest")
    try:
        assert TestClient(app).get(path).status_code == 422
        db.scalar.assert_not_called()
    finally:
        app.dependency_overrides.clear()
