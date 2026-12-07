"""Keep Compose health checks separate from the API liveness contract."""

from unittest.mock import Mock

from sqlalchemy.exc import OperationalError

from app.core import container_runtime
from app.core.database import session
from app.main import readiness


def test_readiness_recovers_using_application_pool(monkeypatch):
    # A connection failure has bounded, generic output and does not stick after recovery.
    begin = Mock(side_effect=OperationalError("SELECT 1", {}, ValueError()))
    monkeypatch.setattr(session.engine, "begin", begin)
    assert readiness().status_code == 503
    begin.side_effect = None
    connection = begin.return_value = Mock()
    transaction = Mock()
    transaction.scalar.return_value = 1
    connection.__enter__ = Mock(return_value=transaction)
    connection.__exit__ = Mock(return_value=False)
    assert readiness().status_code == 200


def test_worker_requires_both_recent_progress_and_database(monkeypatch, tmp_path):
    # A healthy PostgreSQL alone cannot hide a stopped or stalled polling process.
    receipt = tmp_path / "progress"
    monkeypatch.setenv("ODM_WORKER_PROGRESS_FILE", str(receipt))
    monkeypatch.setenv("ODM_WORKER_MAX_IDLE_SECONDS", "10")
    database = Mock(return_value=True)
    monkeypatch.setattr(container_runtime, "database_ready", database)
    monkeypatch.setattr(container_runtime, "monotonic", lambda: 100.0)
    assert not container_runtime.worker_ready()
    container_runtime.record_worker_progress()
    assert container_runtime.worker_ready()
    database.return_value = False
    assert not container_runtime.worker_ready()
    database.return_value = True
    monkeypatch.setattr(container_runtime, "monotonic", lambda: 110.0)
    assert not container_runtime.worker_ready()
