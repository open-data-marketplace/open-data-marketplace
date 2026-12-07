"""The compact workflow trusts server configuration and observed readiness only."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import app
from app.semantic_index.administration import router, setup
from app.semantic_index.administration.runtime import SemanticServiceController
from app.semantic_index.administration.schemas import SemanticSetupStatus
from app.semantic_index.indexing.fakes import FakeEmbeddingService
from app.users.model import User


def snapshot(state: str = "PREPARED") -> SemanticSetupStatus:
    """Keep control tests independent of database and external-service availability."""
    return SemanticSetupStatus.model_validate(
        {
            "state": state,
            "available_models": [],
            "active_model_id": 1 if state != "MODEL_AVAILABLE" else None,
            "active_model_name": "configured-model",
            "requires_model_switch": False,
            "vector_store_ready": state != "MODEL_AVAILABLE",
            "worker_ready": state == "READY",
            "detail": "Observed service status.",
        }
    )


@pytest.fixture
def service():
    controller = MagicMock(spec=SemanticServiceController)
    controller.start_indexing = AsyncMock()
    return setup.SemanticSetupService(controller)


def test_fingerprint_uses_safe_vector_identity_not_credentials():
    info = asyncio.run(FakeEmbeddingService().get_info())
    model = setup.configured_model(info)
    assert model is not None
    assert len(model.configuration_id) == 64
    assert set(model.model_dump()) == {
        "configuration_id",
        "provider",
        "deployment_name",
        "model_revision",
        "embedding_dimensions",
    }
    changed = setup.configured_model(info.model_copy(update={"dimensions": 16}))
    assert changed is not None and changed.configuration_id != model.configuration_id
    assert (
        setup.configured_model(info.model_copy(update={"model_revision": None})) is None
    )


def test_start_rejects_unprepared_configuration(service, monkeypatch):
    monkeypatch.setattr(
        service, "status", AsyncMock(return_value=snapshot("MODEL_AVAILABLE"))
    )
    with pytest.raises(HTTPException) as error:
        asyncio.run(service.start(User(id=7, role="admin")))
    assert error.value.status_code == 409
    service.controller.start_indexing.assert_not_awaited()


def test_start_uses_existing_supervisor_and_waits_for_observed_readiness(
    service, monkeypatch
):
    states = AsyncMock(
        side_effect=[snapshot(), snapshot("STARTING"), snapshot("READY")]
    )
    monkeypatch.setattr(service, "status", states)
    result = asyncio.run(service.start(User(id=7, role="admin")))
    assert result.worker_ready and result.state == "READY"
    service.controller.start_indexing.assert_awaited_once()
    assert states.await_count == 3


def test_ready_start_is_idempotent(service, monkeypatch):
    monkeypatch.setattr(service, "status", AsyncMock(return_value=snapshot("READY")))
    assert asyncio.run(service.start(User(id=7, role="admin"))).worker_ready
    service.controller.start_indexing.assert_not_awaited()


def test_pending_worker_never_returns_success(service, monkeypatch):
    monkeypatch.setattr(service, "status", AsyncMock(return_value=snapshot("STARTING")))
    monkeypatch.setattr(setup, "START_WAIT_SECONDS", 0)
    with pytest.raises(HTTPException) as error:
        asyncio.run(service.start(User(id=7, role="admin")))
    assert error.value.status_code == 503
    assert "not ready" in error.value.detail


def test_setup_operations_reject_non_administrators(service):
    actor = User(id=9, role="guest")
    for operation in (service.status, service.start):
        with pytest.raises(HTTPException) as error:
            asyncio.run(operation(actor))
        assert error.value.status_code == 403
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            service.prepare(
                actor, setup.SemanticPrepareRequest(configuration_id="untrusted")
            )
        )
    assert error.value.status_code == 403


def test_setup_endpoints_reject_missing_and_guest_sessions(monkeypatch):
    client = TestClient(app)
    requests = [
        ("GET", "/admin/semantic-services/setup"),
        ("POST", "/admin/semantic-services/prepare"),
        ("POST", "/admin/semantic-services/start"),
    ]
    for method, path in requests:
        assert client.request(method, path, json={}).status_code == 401
    monkeypatch.setattr(
        router, "get_current_user", lambda _db, _token: User(id=9, role="guest")
    )
    for method, path in requests:
        assert client.request(method, path, json={}).status_code == 403
