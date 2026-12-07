"""Global queue projections and cancellation against real isolated PostgreSQL."""

from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.assets.service import _utcnow
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.model import SourceSystem
from app.source_systems.model import SourceSystemSyncRun as Run
from app.source_systems.queue_service import cancel_waiting, read_queue, sources
from app.users.model import User
from tests.conftest import application_catalogue_routing, isolated_catalogue


@pytest.fixture
def queue():
    # Only owned catalogue rows represent historical/running states; no real application scan is rewritten.
    with isolated_catalogue("_scan_queue_overview_test") as catalogue:
        engine, _ = catalogue
        with application_catalogue_routing(catalogue), Session(engine) as db:
            admin = User(
                username="queue_" + uuid4().hex,
                email="",
                password="unused",
                role="admin",
            )
            db.add(admin)
            db.flush()
            a = SourceSystem(
                code="uc_queue",
                name="Customer Analytics Unity Catalog",
                source_type="unity_catalog",
            )
            b = SourceSystem(
                code="mysql_queue", name="Claims analytics", source_type="mysql"
            )
            db.add_all([a, b])
            db.flush()
            now = _utcnow()
            rows = [
                Run(
                    source_system_id=a.id,
                    trigger_type="manual",
                    status="running",
                    requested_by_id=admin.id,
                    started_at=now - timedelta(minutes=10),
                    progress_json={"phase": "reading"},
                ),
                Run(
                    source_system_id=a.id,
                    trigger_type="api",
                    scope_json={"catalogs": ["MixedCase"], "schemas": ["sales"]},
                    requested_by_id=admin.id,
                ),
                Run(source_system_id=b.id, trigger_type="scheduled"),
                Run(
                    source_system_id=b.id,
                    trigger_type="manual",
                    status="succeeded",
                    started_at=now - timedelta(hours=2),
                    completed_at=now,
                ),
                Run(
                    source_system_id=b.id,
                    trigger_type="api",
                    status="cancelled",
                    completed_at=now,
                ),
                Run(
                    source_system_id=b.id,
                    trigger_type="scheduled",
                    status="queued",
                    started_at=now - timedelta(minutes=5),
                    progress_json={"phase": "reconciling"},
                ),
            ]
            db.add_all(rows)
            db.commit()
            yield engine, admin, a, b, rows


def test_exact_projection_filters_summary_and_parked_parent(queue):
    # Already-started parked parents are active, never cancellable pending requests.
    engine, admin, a, b, rows = queue
    with Session(engine) as db:
        page = read_queue(db, admin)
        assert page.total == 6
        assert [r.id for r in page.items] == sorted((r.id for r in rows), reverse=True)
        assert page.summary.running == 2 and page.summary.queued == 2
        assert page.summary.succeeded_today == 1 and page.summary.cancelled_today == 1
        assert page.items[0].status == "running" and not page.items[0].can_cancel
        waiting = next(r for r in page.items if r.id == rows[1].id)
        assert waiting.waiting_for_id == rows[0].id
        assert (
            waiting.scope_label == "MixedCase.sales"
            and waiting.requested_by == admin.username
        )
        assert read_queue(db, admin, status="running").total == 2
        assert read_queue(db, admin, status="queued").total == 2
        assert read_queue(db, admin, source_id=a.id).total == 2
        assert read_queue(db, admin, trigger="scheduled").total == 2
        assert (
            read_queue(db, admin, search="#" + str(rows[1].id)).items[0].id
            == rows[1].id
        )
        assert (
            read_queue(
                db,
                admin,
                search="customer",
                source_id=a.id,
                trigger="api",
                status="queued",
            ).total
            == 1
        )
        assert read_queue(db, admin, search="Customer").items
        assert not read_queue(db, admin, search="%").items
        assert not read_queue(db, admin, search="9999999999").items
        assert not read_queue(db, admin, offset=100).items
        selected = read_queue(db, admin, source_id=a.id).selected_source
        assert selected is not None and selected.name == a.name
        assert sources(db, admin, "Claims")[0].id == b.id


def test_projection_stays_narrow_and_does_not_mutate(queue):
    # Large historical JSON and secrets must never be returned or hydrated into ORM entities for a list page.
    engine, admin, _, _, rows = queue
    # HTTP authentication has already loaded the account before entering the list service.
    _ = admin.role
    statements = []

    def collect(_conn, _cursor, sql, _params, _context, _many):
        # Capture shapes only; payload values and credentials are not test output.
        statements.append(sql)

    event.listen(engine, "before_cursor_execute", collect)
    try:
        with Session(engine) as db:
            page = read_queue(db, admin, limit=2)
            assert len(page.items) == 2
            assert not any(
                key in page.model_dump_json()
                for key in (
                    "mapping_snapshot",
                    "scope_json",
                    "request_key",
                    "lease_token",
                    "encrypted_password",
                )
            )
            assert not any(isinstance(obj, Run) for obj in db.identity_map.values())
            db.rollback()
    finally:
        event.remove(engine, "before_cursor_execute", collect)
    assert len(statements) <= 5
    assert not any(
        sql.lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE"))
        for sql in statements
    )


def test_cancel_only_unstarted_and_preserve_older_generation(queue):
    # Stale or forged cancellation cannot stop running or already-terminal work.
    engine, admin, a, _, rows = queue
    with Session(engine) as db:
        before = db.get_one(SourceSystem, a.id).execution_generation
        result = cancel_waiting(db, admin, rows[1].id)
        assert result.status == "cancelled"
        assert db.get_one(SourceSystem, a.id).execution_generation == before
        assert db.get_one(Run, rows[0].id).status == "running"
        assert db.get_one(Run, rows[1].id).completed_at is not None
    for row in (rows[0], rows[1], rows[3], rows[5]):
        with Session(engine) as db, pytest.raises(HTTPException) as error:
            cancel_waiting(db, admin, row.id)
        assert error.value.status_code == 409


def test_non_admin_cannot_read_counts_options_or_cancel(queue):
    # Operational cross-Source visibility is administrator-only, including summary and source names.
    engine, _, _, _, rows = queue
    guest = User(id=987, role="guest")
    with Session(engine) as db:
        for call in (
            lambda: read_queue(db, guest),
            lambda: sources(db, guest, ""),
            lambda: cancel_waiting(db, guest, rows[1].id),
        ):
            with pytest.raises(HTTPException) as error:
                call()
            assert error.value.status_code == 403


def test_public_contract_validation_and_unauthorized_access(queue):
    # HTTP validation constrains filters and pagination before SQL; browser checks are not authorization.
    _, admin, _, _, _ = queue
    app.dependency_overrides[get_current_user] = lambda: admin
    client = TestClient(app)
    try:
        assert client.get("/source-scan-queue").status_code == 200
        for query in (
            "limit=0",
            "limit=101",
            "offset=-1",
            "source_id=0",
            "status=unknown",
            "trigger=bogus",
            "period=forever",
        ):
            assert client.get("/source-scan-queue?" + query).status_code == 422
        app.dependency_overrides[get_current_user] = lambda: User(id=987, role="guest")
        assert client.get("/source-scan-queue").status_code == 403
        assert client.get("/source-scan-queue/sources").status_code == 403
    finally:
        app.dependency_overrides.clear()
