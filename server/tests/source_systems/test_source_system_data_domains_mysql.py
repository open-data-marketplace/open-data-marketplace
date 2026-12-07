"""Enterprise capabilities and exact data-domain associations on isolated PostgreSQL 8."""

from collections.abc import Generator
from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.main import app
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
    domains: list[Domain]


@pytest.fixture
def world(mysql_catalogue) -> Generator[World, None, None]:
    # Service commits remain inside a rollback boundary without resetting any shared catalogue.
    engine, _ = mysql_catalogue
    with (
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        owner = User(
            username=f"source-domain-{uuid4().hex}",
            password="unused",
            email="",
            role="admin",
        )
        db.add(owner)
        db.flush()
        domains = [
            Domain(
                name=f"Domain {number}",
                description="Business meaning",
                functional_owner_id=owner.id,
            )
            for number in range(2)
        ]
        db.add_all(domains)
        db.commit()
        state = World(db, TestClient(app), owner, domains)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: state.actor
        try:
            yield state
        finally:
            app.dependency_overrides.clear()
            transaction.rollback()


def create(world: World, **fields: object) -> dict:
    # Unique platform identities avoid collisions with unrelated test fixtures.
    code = f"scope_{uuid4().hex}"
    response = world.client.post(
        "/source-systems",
        json={"code": code, "name": code, "source_type": "mysql", **fields},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_switch_preserve_and_resolve_domain_name(world: World) -> None:
    # Null always means shared capability; omitted PATCH fields preserve a specific domain.
    shared = create(world)
    assert shared["data_domain_id"] is None and shared["data_domain_name"] is None
    specific = create(world, data_domain_id=world.domains[0].id)
    path = f"/source-systems/{specific['id']}"
    assert specific["data_domain_name"] == world.domains[0].name
    assert world.client.get(path).json()["data_domain_id"] == world.domains[0].id
    preserved = world.client.patch(
        path, json={"description": "Keep this association"}
    ).json()
    assert preserved["data_domain_id"] == world.domains[0].id
    for identifier in (world.domains[1].id, None, world.domains[0].id, None):
        response = world.client.patch(path, json={"data_domain_id": identifier})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["data_domain_id"] == identifier
        assert body["data_domain_name"] == (
            next(domain.name for domain in world.domains if domain.id == identifier)
            if identifier
            else None
        )
        assert body["application_owner_id"] is None and body["is_active"] is True


@pytest.mark.parametrize("identifier", [0, -1, 2147483647, "invalid", True, "1"])
def test_rejects_unknown_or_invalid_domains_without_changing_saved_scope(
    world: World, identifier: object
) -> None:
    # A rejected association never changes an existing enterprise or domain-specific capability.
    system = create(world, data_domain_id=world.domains[0].id)
    path = f"/source-systems/{system['id']}"
    assert (
        world.client.patch(path, json={"data_domain_id": identifier}).status_code == 422
    )
    assert (
        world.client.post(
            "/source-systems",
            json={
                "code": "invalid_scope",
                "name": "Invalid scope",
                "source_type": "mysql",
                "data_domain_id": identifier,
            },
        ).status_code
        == 422
    )
    assert world.client.get(path).json()["data_domain_id"] == world.domains[0].id


def test_filter_counts_pagination_options_and_authorization(world: World) -> None:
    # Exact-domain and enterprise filters combine with existing filters before pagination.
    shared = create(world, data_domain_id=None)
    first = create(world, data_domain_id=world.domains[0].id)
    create(world, data_domain_id=world.domains[1].id)
    for value, expected in (("null", shared), (str(world.domains[0].id), first)):
        response = world.client.get(
            "/source-systems",
            params={"data_domain_id": value, "source_types": "mysql", "limit": 1},
        )
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 1
        assert response.json()["items"][0]["id"] == expected["id"]
        assert (
            world.client.get(
                "/source-systems", params={"data_domain_id": value, "offset": 1}
            ).json()["items"]
            == []
        )
    assert world.client.get("/source-systems").json()["total"] == 3
    choices = world.client.get("/source-systems/filter-options").json()["data_domains"]
    assert {domain.id for domain in world.domains} <= {
        choice["id"] for choice in choices
    }
    assert world.client.get("/source-systems?data_domain_id=0").status_code == 422
    world.actor.role = "guest"
    assert world.client.get(f"/source-systems/{first['id']}").status_code == 200
    assert (
        world.client.patch(
            f"/source-systems/{first['id']}", json={"data_domain_id": None}
        ).status_code
        == 403
    )
    assert (
        world.client.post(
            "/source-systems",
            json={
                "code": "forbidden",
                "name": "Forbidden",
                "source_type": "mysql",
                "data_domain_id": world.domains[0].id,
            },
        ).status_code
        == 403
    )


def test_domain_deletion_cannot_silently_create_enterprise_sharing(
    world: World,
) -> None:
    # Domain removal must never widen an existing source's scope or delete its provenance.
    source = create(world, data_domain_id=world.domains[0].id)
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.delete(world.domains[0])
        world.db.flush()
    assert (
        world.client.get(f"/source-systems/{source['id']}").json()["data_domain_id"]
        == world.domains[0].id
    )
    key = next(
        key
        for key in inspect(engine).get_foreign_keys("source_system")
        if key["constrained_columns"] == ["data_domain_id"]
    )
    assert key.get("options", {}).get("ondelete") == "RESTRICT"
