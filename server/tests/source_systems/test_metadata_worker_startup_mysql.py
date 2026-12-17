"""A real API-managed worker consumes an accepted job without a separately launched worker."""

import asyncio
import json
import os
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets.model import Asset
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput, ScopeRuleInput
from app.source_systems.scan_service import get_policy, preview, publish, save_draft
from app.users.model import User
from tests.conftest import application_catalogue_routing, isolated_catalogue
from tests.core.logging_test_helpers import (
    metadata_fixture_arguments,
    production_tls_environment,
)
from tests.core.test_outbound_tls import make_test_tls_context

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


@pytest.fixture
def worker_catalogue():
    # Each process-start test owns a fresh schema, including after an interrupted validation session.
    suffix = uuid4().hex[:8]
    with (
        isolated_catalogue("_worker_" + suffix + "_test") as catalogue,
        application_catalogue_routing(catalogue),
    ):
        isolated, _ = catalogue
        # Keep independent parent API sessions alongside the isolated worker's catalogue.
        yield catalogue, isolated.url.username, isolated.url.password


@pytest.mark.parametrize("trigger", ["manual", "scheduled"])
def test_api_startup_consumes_an_authorized_scan_in_a_separate_process(
    worker_catalogue, monkeypatch, capfd, tmp_path, trigger
):
    # The fixture owns the entire schema and HTTP source; no development queue or live connector is touched.
    (isolated, _config), username, password = worker_catalogue
    factory = sessionmaker(isolated, expire_on_commit=False)

    class CatalogFixture(BaseHTTPRequestHandler):
        def do_GET(self):
            # A successful empty schema listing is genuine controlled source metadata, not table-row data.
            if self.path.startswith("/api/2.1/unity-catalog/catalogs"):
                payload = {
                    "catalogs": [
                        {
                            "name": "automatic_worker_fixture",
                            "id": "controlled-catalog-id",
                        }
                    ]
                }
            elif self.path.startswith("/api/2.1/unity-catalog/schemas"):
                payload = {"schemas": []}
            else:
                self.send_error(404)
                return
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            # Provider request output is unnecessary for this controlled integration check.
            pass

    # Production workers discover metadata through a real, trusted HTTPS fixture.
    tls, root_ca = make_test_tls_context(tmp_path)
    monkeypatch.setenv("EXTRA_CA_CERTS", str(root_ca))
    server = ThreadingHTTPServer(("127.0.0.1", 0), CatalogFixture)
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    # Approve only the disposable provider endpoint for the production-mode worker.
    monkeypatch.setenv(
        "SOURCE_EGRESS_ALLOWLIST", json.dumps([f"localhost:{server.server_port}"])
    )
    with factory() as db, db.begin():
        actor = User(
            username="automatic_worker_admin",
            email="worker@example.test",
            password="!controlled-test-no-login",
            role="admin",
        )
        source = SourceSystem(
            code="automatic_worker_fixture",
            name="Controlled automatic worker",
            source_type="unity_catalog",
        )
        db.add_all([actor, source])
        db.flush()
        db.add(
            SourceSystemConnection(
                source_system_id=source.id,
                connector_type="unity_catalog",
                host="localhost",
                port=server.server_port,
                username="metadata_reader",
                connection_options_json={
                    "protocol": "https",
                    "authentication": "none",
                    "scan_all_catalogs": True,
                },
                is_enabled=True,
            )
        )
        source_id, actor_id = source.id, actor.id

    # Keep an explicit Include policy; scan-all admits the enterprise-shared fixture without a Domain.
    with factory() as db:
        actor = db.get_one(User, actor_id)
        source = db.get_one(SourceSystem, source_id)
        settings = PolicyInput(
            catalog_review_enabled=True,
            default_scan_action="exclude",
            scope_rules=[
                ScopeRuleInput(
                    name="Worker fixture",
                    logical_key="12345678-1234-1234-1234-123456789012",
                    kind="catalog",
                    pattern=source.code,
                    action="include",
                )
            ],
            domain_rules=[
                DomainRuleInput(
                    name="Worker fixture",
                    logical_key="12345678-1234-1234-1234-123456789012",
                    kind="catalog",
                    pattern=source.code,
                    action="enterprise_shared",
                )
            ],
        )
        draft = save_draft(db, actor, source_id, settings)
        review = preview(db, source, get_policy(db, source_id, draft.id))
        publish(db, actor, source_id, draft.id, review.token, launch_scan=False)
        if trigger == "scheduled":
            # Only this disposable Source is due; the API-owned worker must enqueue it itself.
            db.add(
                SourceSystemSyncSchedule(
                    source_system_id=source_id,
                    is_enabled=True,
                    interval_minutes=60,
                    next_run_at=datetime(2000, 1, 1),
                )
            )
            db.commit()

    def session():
        # The HTTP request and real child worker share only the fixture's PostgreSQL schema.
        with factory() as db:
            yield db

    monkeypatch.setenv("ENV", "PRODUCTION")

    # Keep the real worker and stdout transport, using the loopback test database in that child.
    spawn = asyncio.create_subprocess_exec

    async def spawn_with_fixture_database(executable, *args, **kwargs):
        if args == ("-m", "scripts.sync_worker"):
            args = metadata_fixture_arguments(args[1])
            # Only the child imports production configuration before selecting its fixture transport.
            kwargs["env"] = {
                **os.environ,
                **(kwargs.get("env") or {}),
                **production_tls_environment(),
            }
        return await spawn(executable, *args, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn_with_fixture_database)
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    monkeypatch.setenv("SYNC_WORKER_AUTOSTART", "true")
    monkeypatch.setenv("SYNC_WORKER_POLL_SECONDS", "0.1")
    monkeypatch.setenv("SYNC_SCHEDULER_POLL_SECONDS", "0.1")
    database = isolated.url.database
    assert database is not None
    monkeypatch.setenv("DB_NAME", database)
    # Catalogue routing already sets the child search path. A second owner can restore a dropped schema.
    assert os.environ["PGOPTIONS"] == isolated.url.query["options"]
    monkeypatch.setenv("DB_USER", username)
    monkeypatch.setenv("DB_PASSWORD", password)
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_user] = lambda: User(
        id=actor_id, role="admin", session_version=0
    )
    pid = None
    try:
        with TestClient(app) as client:
            owner = app.state.metadata_worker_supervisor
            assert owner is not None and owner.process is not None
            pid = owner.process.pid
            assert pid != os.getpid()
            run_id, correlation_id = None, None
            if trigger == "manual":
                accepted = client.post(f"/source-systems/{source_id}/sync")
                assert accepted.status_code == 202
                run_id = accepted.json()["id"]
                correlation_id = accepted.headers["X-Request-ID"]
                assert accepted.json().get("log_correlation_id") is None
                assert correlation_id not in accepted.text
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                with factory() as db:
                    run = db.scalar(
                        select(SourceSystemSyncRun).where(
                            SourceSystemSyncRun.source_system_id == source_id
                        )
                    )
                    if run is not None and run.status not in {"queued", "running"}:
                        run_id = run.id
                        assert run.status == "succeeded", run.error_code
                        assert run.trigger_type == trigger
                        assert run.started_at is not None
                        assert run.assets_created == 1
                        if trigger == "scheduled":
                            # Scheduled requests have their own durable correlation identity, not an HTTP ID.
                            assert run.log_correlation_id is not None
                            correlation_id = run.log_correlation_id
                        assert run.log_correlation_id == correlation_id
                        break
                time.sleep(0.1)
            else:
                pytest.fail("API-managed worker did not complete the controlled scan")
            with factory() as db:
                imported = db.scalars(
                    select(Asset).where(Asset.source_system_id == source_id)
                ).all()
                assert (
                    len(imported) == 1
                    and imported[0].name == "automatic_worker_fixture"
                )
            progress = client.get(
                f"/source-systems/{source_id}/sync-runs/{run_id}/progress"
            )
            assert progress.status_code == 200
            assert progress.json()["status"] == "succeeded"
            if correlation_id is not None:
                assert correlation_id not in progress.text
        # Inspect rendered output from both processes after the worker has flushed its logs.
        rows = [
            json.loads(line)
            for line in capfd.readouterr().out.splitlines()
            if line.startswith("{")
        ]
        assert not any(
            row["event"]
            in {
                "scheduler_started",
                "scheduler_poll_completed",
                "poll_completed",
            }
            or (
                row["event"] in {"scan_worker_activity", "scan_telemetry"}
                and row[row["event"]]["run_id"] == 0
            )
            for row in rows
        )
        receipts = []
        if trigger == "manual":
            request = next(
                row
                for row in rows
                if row["event"] == "http.request_completed"
                and row.get("correlation_id") == correlation_id
            )
            assert request["status_code"] == 202
            receipts.append(request)
        summary = next(
            row
            for row in rows
            if row["event"] == "scan_telemetry" and row.get("scan_job_id") == run_id
        )
        assert summary.get("correlation_id") == correlation_id
        assert summary["worker_id"] == f"scanner:{pid}"
        # One logical lifecycle drives the existing counters and API receipt.
        lifecycle = [
            row
            for row in rows
            if row.get("scan_job_id") == run_id and row["event"].startswith("scan.")
        ]
        # The worker can claim as soon as the queue commit is visible, even before the API emits.
        assert sum(row["event"] == "scan.queued" for row in lifecycle) == 1
        assert [row["event"] for row in lifecycle if row["event"] != "scan.queued"] == [
            "scan.started",
            "scan.finalization_started",
            "scan.completed",
        ]
        assert all(row.get("correlation_id") == correlation_id for row in lifecycle)
        completed = next(row for row in lifecycle if row["event"] == "scan.completed")
        assert completed["status"] == "succeeded"
        assert completed["assets_created"] == 1
        # Save only the correlation proof, rather than the provider or diagnostic payloads.
        fields = {
            "event",
            "correlation_id",
            "worker_id",
            "scan_job_id",
            "source_system_id",
            "status_code",
        }
        (tmp_path / "correlation.jsonl").write_text(
            "\n".join(
                json.dumps({k: v for k, v in row.items() if k in fields})
                for row in (*receipts, *lifecycle, summary)
            )
        )
        # Closing/reloading the API stops its child rather than leaving an unmanaged worker behind.
        assert pid is not None
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    finally:
        app.dependency_overrides.clear()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
