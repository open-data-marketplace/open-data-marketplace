"""Domain and Source System changes retain accountable, content-free audit receipts."""

import json
from collections.abc import Generator
from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.audit.model import AuditRecord
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.main import app
from app.source_systems.model import SourceSystem
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


@dataclass
class World:
    db: Session
    client: TestClient
    actor: User
    admin: User
    owner: User
    reader: User
    domains: list[ApplicationDomain]
    data_domain: Domain
    audit_start: int


@pytest.fixture
def world() -> Generator[World, None, None]:
    # Each API request starts without attribution inherited from earlier requests in this isolated fixture.
    with (
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        admin, owner, reader = [
            User(username=uuid4().hex, password="unused", email="", role=role)
            for role in ("admin", "guest", "guest")
        ]
        db.add_all([admin, owner, reader])
        db.flush()
        domains = [
            ApplicationDomain(
                name=uuid4().hex,
                description="private domain content",
                application_domain_owner_id=user.id,
            )
            for user in (owner, admin)
        ]
        data_domain = Domain(
            name=uuid4().hex,
            description="private data domain",
            functional_owner_id=admin.id,
        )
        db.add_all([*domains, data_domain])
        db.commit()
        # Migration fixtures can reuse business IDs while deliberately retaining earlier audit history.
        audit_start = db.scalar(select(func.max(AuditRecord.id))) or 0
        state = World(
            db,
            TestClient(app),
            admin,
            admin,
            owner,
            reader,
            domains,
            data_domain,
            audit_start,
        )

        def request_session():
            # A missing caller binding must fail these checks even when the previous request was attributed.
            db.info.clear()
            try:
                yield db
            finally:
                db.info.clear()

        app.dependency_overrides[get_db] = request_session
        app.dependency_overrides[get_current_user] = lambda: state.actor
        try:
            yield state
        finally:
            app.dependency_overrides.clear()
            db.info.clear()
            transaction.rollback()


def receipts(world: World, table: str, identity: int) -> list[AuditRecord]:
    # Inspect one object's receipts without confusing them with related responsibility changes.
    return list(
        world.db.scalars(
            select(AuditRecord)
            .where(
                AuditRecord.id > world.audit_start,
                AuditRecord.object_type == table,
                AuditRecord.object_id == str(identity),
            )
            .order_by(AuditRecord.id)
        )
    )


def governance(row: AuditRecord) -> dict:
    # Safe numeric references are structured inside the existing content-free description.
    return json.loads(row.description.split("; governance: ")[1])


def create_source(world: World, **fields: object):
    # Fresh identities make assignment auditing independent of catalogue naming conflicts.
    code = f"audit_{uuid4().hex}"
    response = world.client.post(
        "/source-systems",
        json={"code": code, "name": code, "source_type": "mysql", **fields},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_application_domain_create_edit_move_and_owner_transfer(world: World):
    # Changes in parentage and accountability explain inherited source-management authority.
    body = {
        "name": uuid4().hex,
        "description": "private domain content",
        "application_domain_owner_id": world.owner.id,
    }
    response = world.client.post("/application-domains", json=body)
    assert response.status_code == 201, response.text
    identity = response.json()["id"]
    path = f"/application-domains/{identity}"
    rows = receipts(world, "application_domain", identity)
    assert (
        len(rows) == 1
        and rows[0].operation == "create"
        and rows[0].user_id == world.admin.id
    )
    assert governance(rows[0])["after"]["application_domain_owner_id"] == world.owner.id
    world.actor = world.owner
    body.update(
        name="changed private name",
        description="changed private description",
        parent_application_domain_id=world.domains[0].id,
    )
    assert world.client.put(path, json=body).status_code == 200
    row = receipts(world, "application_domain", identity)[-1]
    assert row.operation == "update" and row.user_id == world.owner.id
    assert (
        "name" in row.description
        and "description" in row.description
        and "changed private" not in row.description
    )
    assert governance(row)["before"]["parent_application_domain_id"] is None
    assert (
        governance(row)["after"]["parent_application_domain_id"] == world.domains[0].id
    )
    world.actor = world.admin
    body.update(
        application_domain_owner_id=world.admin.id, parent_application_domain_id=None
    )
    assert world.client.put(path, json=body).status_code == 200
    row = receipts(world, "application_domain", identity)[-1]
    assert governance(row)["before"]["application_domain_owner_id"] == world.owner.id
    assert governance(row)["after"]["application_domain_owner_id"] == world.admin.id
    # Ownership projection replacement flushes the parent move before its separate owner update.
    assert any(
        "parent_application_domain_id" in governance(change).get("after", {})
        and governance(change)["after"]["parent_application_domain_id"] is None
        for change in receipts(world, "application_domain", identity)
    )
    ownership = list(
        world.db.scalars(
            select(AuditRecord)
            .where(
                AuditRecord.id > world.audit_start,
                AuditRecord.object_type == "user_application_domain_responsibility",
                AuditRecord.user_id.in_([world.admin.id, world.owner.id]),
            )
            .order_by(AuditRecord.id)
        )
    )
    assert [row.operation for row in ownership] == ["create", "delete", "create"]
    assert all(row.user_id == world.admin.id for row in ownership)


def test_custodian_add_remove_and_domain_delete(world: World):
    # Removed responsibilities retain the domain, custodian and role in the owner's audit history.
    world.actor = world.owner
    response = world.client.post(
        f"/application-domains/{world.domains[0].id}/custodians",
        json={"user_id": world.reader.id},
    )
    assert response.status_code == 201, response.text
    identity = response.json()["id"]
    path = f"/application-domains/{world.domains[0].id}/custodians/{identity}"
    assert world.client.delete(path).status_code == 204
    rows = receipts(world, "user_application_domain_responsibility", identity)
    assert [row.operation for row in rows] == ["create", "delete"]
    assert all(row.user_id == world.owner.id for row in rows)
    assert governance(rows[0])["after"]["application_domain_id"] == world.domains[0].id
    assert governance(rows[1])["before"]["user_id"] == world.reader.id
    assert governance(rows[1])["before"]["role"] == "data_custodian"
    domain_id = world.domains[0].id
    assert world.client.delete(f"/application-domains/{domain_id}").status_code == 204
    assert receipts(world, "application_domain", domain_id)[-1].operation == "delete"


def test_source_create_edit_and_deactivate(world: World):
    # Administrators configure sources; owner description changes retain their own audit identity.
    source = create_source(world, application_domain_id=world.domains[0].id)
    identity = source["id"]
    path = f"/source-systems/{identity}"
    world.actor = world.owner
    assert (
        world.client.patch(
            path, json={"description": "private source description"}
        ).status_code
        == 200
    )
    assert world.client.delete(path).status_code == 403
    world.actor = world.admin
    assert world.client.delete(path).status_code == 200
    rows = receipts(world, "source_system", identity)
    assert [row.operation for row in rows] == ["create", "update", "update"]
    assert [row.user_id for row in rows] == [
        world.admin.id,
        world.owner.id,
        world.admin.id,
    ]
    assert "private source description" not in rows[1].description
    assert governance(rows[2]) == {
        "before": {"is_active": True},
        "after": {"is_active": False},
    }


def test_source_domain_assignment_removal_reads_and_noops(world: World):
    # Domain IDs and explicit nulls describe scope changes; reads and unchanged edits add no receipts.
    source = create_source(world)
    path = f"/source-systems/{source['id']}"
    assigned = {
        "application_domain_id": world.domains[0].id,
        "data_domain_id": world.data_domain.id,
    }
    assert world.client.patch(path, json=assigned).status_code == 200
    assert governance(receipts(world, "source_system", source["id"])[-1]) == {
        "before": {key: None for key in assigned},
        "after": assigned,
    }
    assert world.client.get(path).status_code == 200
    assert world.client.patch(path, json=assigned).status_code == 200
    assert len(receipts(world, "source_system", source["id"])) == 2
    assert (
        world.client.patch(path, json={"application_domain_id": None}).status_code
        == 200
    )
    assert governance(receipts(world, "source_system", source["id"])[-1]) == {
        "before": {"application_domain_id": world.domains[0].id},
        "after": {"application_domain_id": None},
    }
    assert world.client.patch(path, json={"data_domain_id": None}).status_code == 200
    assert (
        governance(receipts(world, "source_system", source["id"])[-1])["after"][
            "data_domain_id"
        ]
        is None
    )


def test_legacy_source_scope_binds_its_own_actor(world: World):
    # This alternative endpoint must audit the canonical source and its compatibility record together.
    source = create_source(world)
    path = f"/lineage/source-scopes/{source['id']}"
    for domain_id in (world.domains[0].id, None):
        assert (
            world.client.put(
                path, json={"application_domain_id": domain_id}
            ).status_code
            == 200
        )
    rows = receipts(world, "source_system", source["id"])
    assert [row.operation for row in rows] == ["create", "update", "update"]
    assert all(row.user_id == world.admin.id for row in rows)
    assert governance(rows[1])["after"]["application_domain_id"] == world.domains[0].id
    assert governance(rows[2])["after"]["application_domain_id"] is None
    assert [
        row.operation for row in receipts(world, "lineage_source_scope", source["id"])
    ] == ["create", "update"]


def test_connection_schedule_and_scan_changes_exclude_secrets(world: World):
    # Administrator connection and schedule changes identify their source without copying configuration values.
    world.actor = world.admin
    source = create_source(world)
    path = f"/source-systems/{source['id']}"
    secret = "synthetic-audit-secret"
    configuration = {
        "connector_type": "mysql",
        "host": "private-host.example",
        "port": 3306,
        "username": "private-reader",
        "is_enabled": True,
        "password": secret,
    }
    response = world.client.put(path + "/connection", json=configuration)
    assert response.status_code == 200, response.text
    identity = response.json()["id"]
    # Changing the credential's host requires an explicitly supplied replacement.
    updated = world.client.put(
        path + "/connection",
        json={
            **configuration,
            "host": "updated-private-host.example",
            "password": secret + "-host",
        },
    )
    assert updated.status_code == 200, updated.text
    assert (
        world.client.put(
            path + "/connection/password", json={"password": secret + "-rotated"}
        ).status_code
        == 200
    )
    assert (
        world.client.put(
            path + "/schedule", json={"interval_minutes": 1440, "is_enabled": True}
        ).status_code
        == 200
    )
    assert (
        world.client.put(
            path + "/schedule", json={"interval_minutes": 720, "is_enabled": True}
        ).status_code
        == 200
    )
    queued = world.client.post(path + "/sync")
    assert queued.status_code == 202, queued.text
    rows = receipts(world, "source_system_connection", identity)
    assert [row.operation for row in rows] == ["create", "update", "update"]
    assert governance(rows[0])["after"]["source_system_id"] == source["id"]
    all_rows = list(
        world.db.scalars(
            select(AuditRecord).where(
                AuditRecord.user_id == world.admin.id,
                AuditRecord.id > world.audit_start,
            )
        )
    )
    assert {
        "source_system_connection",
        "source_system_sync_schedule",
    } <= {row.object_type for row in all_rows}
    # Scan requests live in operational history; configuration receipts stay in the audit log.
    assert "source_system_sync_run" not in {row.object_type for row in all_rows}
    history = world.client.get(path + f"/sync-runs/{queued.json()['id']}/progress")
    assert history.status_code == 200 and history.json()["activities"]
    assert any(
        row.operation == "update" and row.object_type == "source_system_sync_schedule"
        for row in all_rows
    )
    assert all(
        secret not in row.description
        and "private-host" not in row.description
        and "private-reader" not in row.description
        for row in all_rows
    )


@pytest.mark.parametrize("table", ["application_domain", "source_system"])
def test_audit_storage_failure_rolls_back_creation(world: World, table: str):
    # An unavailable audit store cannot leave a successful but unaudited domain or source behind.
    name = uuid4().hex

    def fail_audit(_connection, _cursor, statement, parameters, _context, _executemany):
        # Fail after the business INSERT to prove that both writes share the transaction.
        if statement.startswith("INSERT INTO audit_record"):
            raise OperationalError(
                statement, parameters, RuntimeError("unavailable audit storage")
            )

    event.listen(engine, "before_cursor_execute", fail_audit)
    try:
        with pytest.raises(OperationalError):
            if table == "application_domain":
                world.client.post(
                    "/application-domains",
                    json={
                        "name": name,
                        "description": "private content",
                        "application_domain_owner_id": world.owner.id,
                    },
                )
            else:
                world.client.post(
                    "/source-systems",
                    json={"name": name, "code": f"s_{name}", "source_type": "mysql"},
                )
    finally:
        event.remove(engine, "before_cursor_execute", fail_audit)
        world.db.rollback()
    model = ApplicationDomain if table == "application_domain" else SourceSystem
    assert world.db.scalar(select(model.id).where(model.name == name)) is None


def test_denied_and_invalid_changes_create_no_audit_receipts(world: World):
    # Refusals retain security evidence but must never claim a successful resource change.
    source = create_source(world)
    previous_receipts = set(world.db.scalars(select(AuditRecord.id)))
    world.actor = world.reader
    assert (
        world.client.patch(
            f"/source-systems/{source['id']}", json={"name": "Forbidden"}
        ).status_code
        == 403
    )
    assert (
        world.client.put(
            f"/lineage/source-scopes/{source['id']}",
            json={"application_domain_id": None},
        ).status_code
        == 403
    )
    assert (
        world.client.post(
            "/application-domains",
            json={
                "name": "Forbidden",
                "description": "private",
                "application_domain_owner_id": world.reader.id,
            },
        ).status_code
        == 403
    )
    world.actor = world.admin
    assert (
        world.client.patch(
            f"/source-systems/{source['id']}",
            json={"application_domain_id": 2147483647},
        ).status_code
        == 422
    )
    new_receipts = [
        row
        for row in world.db.scalars(select(AuditRecord))
        if row.id not in previous_receipts
    ]
    assert len(new_receipts) == 3
    assert all(
        row.event_category == "security"
        and row.operation == "authorize"
        and row.outcome == "denied"
        and row.object_type == "security_event"
        and row.object_id == "forbidden"
        for row in new_receipts
    )
    world.db.expire_all()
    unchanged = world.db.get(SourceSystem, source["id"])
    assert unchanged is not None and unchanged.name == source["name"]
    assert unchanged.application_domain_id is None
    assert (
        world.db.scalar(
            select(ApplicationDomain.id).where(ApplicationDomain.name == "Forbidden")
        )
        is None
    )
