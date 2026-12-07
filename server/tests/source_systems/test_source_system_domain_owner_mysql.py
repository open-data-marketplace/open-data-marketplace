"""Source management by canonical Application Domain owners and their descendant branches."""

from collections.abc import Generator
from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems import operations_service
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
    other: User
    domains: list[ApplicationDomain]
    sources: list[SourceSystem]


@pytest.fixture
def world() -> Generator[World, None, None]:
    # Savepoints keep source ownership tests independent of every other catalogue fixture.
    with (
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        admin, owner, other = [
            User(username=uuid4().hex, password="unused", email="", role=role)
            for role in ("admin", "guest", "guest")
        ]
        db.add_all([admin, owner, other])
        db.flush()
        domains = []
        for index in range(4):
            domain = ApplicationDomain(
                name=f"Apps {index}",
                description="Applications",
                application_domain_owner_id=owner.id if index == 0 else other.id,
                parent_application_domain_id=domains[-1].id
                if index in (1, 2)
                else None,
            )
            db.add(domain)
            db.flush()
            domains.append(domain)
        sources = [
            SourceSystem(
                code=f"owner_{uuid4().hex}",
                name=uuid4().hex,
                source_type="mysql",
                application_domain_id=domain.id,
            )
            for domain in domains
        ]
        sources.append(
            SourceSystem(
                code=f"unassigned_{uuid4().hex}", name=uuid4().hex, source_type="mysql"
            )
        )
        db.add_all(sources)
        db.commit()
        state = World(db, TestClient(app), owner, admin, other, domains, sources)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: state.actor
        try:
            yield state
        finally:
            app.dependency_overrides.clear()
            transaction.rollback()


def create(world: World, **fields: object):
    # Unique source identities make assignment failures independent of naming conflicts.
    key = f"owner_{uuid4().hex}"
    return world.client.post(
        "/source-systems",
        json={"code": key, "name": key, "source_type": "mysql", **fields},
    )


def test_only_admin_can_create_sources(world: World) -> None:
    # Ownership grants operational access, never authority to establish a connection.
    options = world.client.get("/source-systems/management-options").json()
    assert options["can_create"] is False
    for domain in world.domains:
        assert create(world, application_domain_id=domain.id).status_code == 403
    assert create(world).status_code == 403
    world.actor = world.admin
    assert create(world, application_domain_id=world.domains[0].id).status_code == 201


@pytest.mark.parametrize("index", range(5))
def test_source_metadata_lifecycle_capabilities_and_managed_filter(
    world: World, index: int
) -> None:
    # Owners manage their own branch; unrelated and null Application Domains stay outside their authority.
    source = world.sources[index]
    allowed = index < 3
    context = world.client.get(
        "/authorization/capabilities",
        params={"resource_type": "source_system", "resource_id": source.id},
    ).json()
    assert context["edit"] is False and context["delete"] is False
    assert context["edit_description"] is allowed and context["scan"] is allowed
    assert world.client.patch(
        f"/source-systems/{source.id}", json={"description": "Owner maintained"}
    ).status_code == (200 if allowed else 403)
    assert world.client.delete(f"/source-systems/{source.id}").status_code == 403
    page = world.client.get(
        "/source-systems", params={"managed": "true", "limit": 1}
    ).json()
    assert page["total"] == 3 and len(page["items"]) == 1
    assert world.client.get(f"/source-systems/{source.id}").status_code == 200


def test_reassignment_requires_current_and_destination_scope(world: World) -> None:
    # An owner cannot release a source into null scope, export it or pull an unrelated source inward.
    path = f"/source-systems/{world.sources[0].id}"
    for destination in (None, world.domains[3].id):
        assert (
            world.client.patch(
                path, json={"application_domain_id": destination}
            ).status_code
            == 403
        )
    assert (
        world.client.patch(
            f"/source-systems/{world.sources[3].id}",
            json={"application_domain_id": world.domains[0].id},
        ).status_code
        == 403
    )
    changed = world.client.patch(
        path, json={"application_domain_id": world.domains[2].id}
    )
    assert changed.status_code == 403
    assert (
        world.client.patch(path, json={"description": "Keep assignment"}).json()[
            "application_domain_id"
        ]
        == world.domains[0].id
    )


@pytest.mark.parametrize("index", [0, 2, 3, 4])
def test_connections_and_schedules_share_the_source_owner_boundary(
    world: World, index: int
) -> None:
    # Ownership never grants connection or schedule configuration, even within its own branch.
    source = world.sources[index]
    path = f"/source-systems/{source.id}"
    body = {
        "connector_type": "mysql",
        "host": "metadata.example",
        "username": "metadata_reader",
        "password": "synthetic-owner-password",
        "port": 3306,
    }
    allowed = index < 3
    response = world.client.put(path + "/connection", json=body)
    assert response.status_code == 403, response.text
    read = world.client.get(path + "/connection")
    assert read.status_code == 403
    assert (
        "synthetic-owner-password" not in read.text
        and "encrypted_password" not in read.text
    )
    schedule = world.client.put(
        path + "/schedule", json={"interval_minutes": 1440, "is_enabled": True}
    )
    assert schedule.status_code == 403, schedule.text
    assert world.client.get(path + "/sync-runs").status_code == (
        200 if allowed else 403
    )


def test_source_ownership_changes_and_hierarchy_moves_are_live(world: World) -> None:
    # Current canonical owners and parents override stale owner-role records and cached model instances.
    world.db.add(
        UserApplicationDomainResponsibility(
            user_id=world.actor.id,
            application_domain_id=world.domains[0].id,
            role="application_domain_owner",
        )
    )
    world.db.commit()
    path = f"/source-systems/{world.sources[2].id}"
    assert (
        world.client.patch(path, json={"description": "Before move"}).status_code == 200
    )
    world.db.execute(
        update(ApplicationDomain)
        .where(ApplicationDomain.id == world.domains[1].id)
        .values(parent_application_domain_id=world.domains[3].id)
    )
    world.db.commit()
    assert (
        world.client.patch(path, json={"description": "After move"}).status_code == 403
    )
    world.db.execute(
        update(ApplicationDomain)
        .where(ApplicationDomain.id == world.domains[0].id)
        .values(application_domain_owner_id=world.other.id)
    )
    world.db.commit()
    assert (
        world.client.get("/source-systems/management-options").json()["can_create"]
        is False
    )
    assert create(world, application_domain_id=world.domains[0].id).status_code == 403


def test_custodians_and_ordinary_users_gain_no_source_management(world: World) -> None:
    # Technical custody and a stale owner responsibility cannot substitute for canonical ownership.
    actor = User(username=uuid4().hex, password="unused", email="", role="guest")
    world.db.add(actor)
    world.db.flush()
    world.db.add(
        UserApplicationDomainResponsibility(
            user_id=actor.id,
            application_domain_id=world.domains[0].id,
            role="data_custodian",
        )
    )
    world.db.commit()
    world.actor = actor
    assert (
        world.client.get("/source-systems/management-options").json()["can_create"]
        is False
    )
    assert create(world, application_domain_id=world.domains[0].id).status_code == 403
    assert (
        world.client.patch(
            f"/source-systems/{world.sources[0].id}", json={"name": "Forbidden"}
        ).status_code
        == 403
    )
    assert (
        world.client.get("/source-systems", params={"managed": "true"}).json()["total"]
        == 0
    )


def test_admin_retains_global_and_null_domain_management(world: World) -> None:
    # Administrator source management remains global and may explicitly leave Application Domain empty.
    world.actor = world.admin
    options = world.client.get("/source-systems/management-options").json()
    assert options["allow_no_application_domain"] is True
    assert len(options["application_domains"]) == 4
    assert create(world).json()["application_domain_id"] is None
    for source in world.sources:
        assert (
            world.client.patch(
                f"/source-systems/{source.id}", json={"description": "Admin"}
            ).status_code
            == 200
        )


def test_owner_cannot_test_drafts(world: World, monkeypatch) -> None:
    # Testing a proposed connection needs owner authority but does not persist a source or credential.
    from unittest.mock import MagicMock

    from app.assets.service import _utcnow
    from app.connectors.models import ConnectionTestResult

    registry = MagicMock()
    registry.create.return_value.test_connection.return_value = ConnectionTestResult(
        success=True, checked_at=_utcnow(), server_version="8.0"
    )
    monkeypatch.setattr(operations_service, "create_default_registry", lambda: registry)
    response = world.client.post(
        "/source-systems/connection/test",
        json={
            "connector_type": "mysql",
            "host": "metadata.example",
            "username": "reader",
            "password": "synthetic-owner-password",
            "port": 3306,
        },
    )
    assert response.status_code == 403
    registry.create.assert_not_called()


@pytest.mark.parametrize("index", [0, 1, 2, 3, 4])
def test_owner_scan_uses_saved_configuration_and_current_scope(
    world: World, index: int
) -> None:
    # Owners may enqueue saved scans in their current branch, with no connection changes or scope override.
    from cryptography.fernet import Fernet

    from app.core.config import encryption_key
    from app.source_systems.model import SourceSystemConnection

    source = world.sources[index]
    world.db.add(
        SourceSystemConnection(
            source_system_id=source.id,
            connector_type="mysql",
            host="source.example",
            port=3306,
            username="reader",
            encrypted_password=Fernet(encryption_key().get_secret_value())
            .encrypt(b"synthetic-only")
            .decode(),
            credential_version=1,
            is_enabled=True,
        )
    )
    world.db.commit()
    path = f"/source-systems/{source.id}"
    assert (
        world.client.post(path + "/sync", json={"databases": ["other"]}).status_code
        == 403
    )
    result = world.client.post(path + "/sync")
    assert result.status_code == (202 if index < 3 else 403), result.text
    if index < 3:
        run_id = result.json()["id"]
        assert (
            world.client.get(path + f"/sync-runs/{run_id}/progress").status_code == 200
        )
        assert (
            world.client.post(path + f"/sync-runs/{run_id}/cancel").status_code == 403
        )


@pytest.mark.parametrize(
    "method,suffix,body",
    [
        ("patch", "", {"name": "Forbidden rename"}),
        ("patch", "", {"description": "Allowed prose", "is_active": True}),
        ("patch", "/connection", {"host": "attacker.example"}),
        ("put", "/connection/password", {"password": "synthetic-replacement"}),
        ("delete", "/connection", None),
        ("delete", "/schedule", None),
        ("post", "/connection/test", None),
        (
            "post",
            "/connection/test-draft",
            {
                "connector_type": "mysql",
                "host": "attacker.example",
                "port": 3306,
                "username": "reader",
            },
        ),
        ("put", "/setup", {"source": {"description": "Setup bypass"}}),
    ],
)
def test_owner_cannot_mutate_configuration_through_alternate_routes(
    world: World, method: str, suffix: str, body: dict | None
) -> None:
    # Explicitly denied operations cannot be recovered through setup, password or draft-test entry points.
    original_description = world.sources[0].description
    path = f"/source-systems/{world.sources[0].id}{suffix}"
    result = world.client.request(method, path, json=body)
    assert result.status_code == 403, result.text
    world.db.refresh(world.sources[0])
    assert world.sources[0].description == original_description
