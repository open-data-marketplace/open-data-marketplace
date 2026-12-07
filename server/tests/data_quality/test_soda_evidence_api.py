"""Asset-level Soda evidence endpoint contract and authorization checks."""

from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_quality.router import router
from app.soda import evidence as soda_evidence
from app.soda.schemas import DataQualityAssetSodaEvidenceRead
from app.users.model import User


def test_soda_evidence_route_sets_no_store_and_returns_service_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The route forwards typed Soda evidence and preserves no-store caching headers.
    db = MagicMock()
    actor = User(id=1, role="admin", is_disabled=False)
    expected = DataQualityAssetSodaEvidenceRead(
        asset_id=5,
        asset_qualified_name="unity_catalog://workspace/catalog/schema/customer",
        datasets=[],
    )
    read_mock = MagicMock(return_value=expected)
    monkeypatch.setattr(soda_evidence, "read_asset_soda_evidence", read_mock)
    api = FastAPI()
    api.include_router(router)
    api.dependency_overrides[get_db] = lambda: db
    api.dependency_overrides[get_current_user] = lambda: actor
    with TestClient(api) as client:
        response = client.get("/data-quality/assets/5/soda-evidence")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["asset_id"] == 5
    called_db, called_actor, called_asset_id = read_mock.call_args.args
    assert called_db is db
    assert called_actor.id == actor.id
    assert called_asset_id == 5


def test_soda_evidence_service_rejects_non_admin_users() -> None:
    # Only administrators can read live provider payloads with stored credentials.
    with pytest.raises(HTTPException) as error:
        soda_evidence.read_asset_soda_evidence(
            MagicMock(),
            User(id=9, role="user", is_disabled=False),
            1,
        )
    assert error.value.status_code == 403


def test_soda_evidence_service_returns_not_found_for_missing_asset() -> None:
    # Missing assets should fail before any provider call attempt.
    db = MagicMock()
    db.execute.return_value.one_or_none.return_value = None
    with pytest.raises(HTTPException) as error:
        soda_evidence.read_asset_soda_evidence(
            db, User(id=1, role="admin", is_disabled=False), 404
        )
    assert error.value.status_code == 404
