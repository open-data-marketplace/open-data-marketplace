"""Optional application context and independent data-domain associations on isolated PostgreSQL 8."""

from collections.abc import Generator
from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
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
    domains: list[ApplicationDomain]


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
            ApplicationDomain(
                name=f"Domain {number}",
                description="Business meaning",
                application_domain_owner_id=owner.id,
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


def test_public_domain_sources_and_counts(world: World, monkeypatch) -> None:
    # Public totals and safe identity pages agree on real direct associations, including inactive ones.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    domain_id = world.domains[0].id
    first = create(world, application_domain_id=domain_id)
    second = create(world, application_domain_id=domain_id, is_active=False)
    create(world, application_domain_id=world.domains[1].id)
    unassigned = create(world)
    prefix = f"/api/public/application-domains/{domain_id}"
    detail = world.client.get(prefix)
    assert detail.status_code == 200, detail.text
    assert detail.json()["source_system_count"] == 2
    domains = world.client.get("/api/public/application-domains?limit=1000").json()
    assert (
        next(row for row in domains if row["id"] == domain_id)["source_system_count"]
        == 2
    )
    page = world.client.get(f"{prefix}/source-systems?limit=1").json()
    later = world.client.get(f"{prefix}/source-systems?limit=1&offset=1").json()
    assert page["total"] == later["total"] == 2
    assert {row["id"] for row in page["items"] + later["items"]} == {
        first["id"],
        second["id"],
    }
    assert set(page["items"][0]) == {"id", "name", "source_type", "is_active"}
    # The explorer's bounded global read preserves inactive and unassigned sources without secrets.
    sources = []
    offset = 0
    while True:
        graph_page = world.client.get(
            f"/api/public/application-domain-explorer/sources?offset={offset}&limit=100"
        ).json()
        sources.extend(graph_page["items"])
        offset += len(graph_page["items"])
        if offset >= graph_page["total"]:
            break
        assert graph_page["items"]
    by_id = {source["id"]: source for source in sources}
    assert by_id[first["id"]]["application_domain_id"] == domain_id
    assert by_id[second["id"]]["is_active"] is False
    assert by_id[unassigned["id"]]["application_domain_id"] is None
    assert set(by_id[first["id"]]) == {
        "id",
        "name",
        "source_type",
        "is_active",
        "application_domain_id",
    }
    assert (
        world.client.get(f"/api/public/source-systems/{first['id']}").json()
        == by_id[first["id"]]
    )
    assert (
        world.client.get(f"/api/application-domains/{domain_id}/source-systems").json()[
            "total"
        ]
        == 2
    )


def test_create_switch_preserve_and_resolve_application_domain_name(
    world: World,
) -> None:
    # Null means No Application Domain; omission preserves existing application context.
    shared = create(world)
    assert (
        shared["application_domain_id"] is None
        and shared["application_domain_name"] is None
    )
    specific = create(world, application_domain_id=world.domains[0].id)
    path = f"/source-systems/{specific['id']}"
    assert specific["application_domain_name"] == world.domains[0].name
    assert world.client.get(path).json()["application_domain_id"] == world.domains[0].id
    preserved = world.client.patch(
        path, json={"description": "Keep this association"}
    ).json()
    assert preserved["application_domain_id"] == world.domains[0].id
    for identifier in (world.domains[1].id, None, world.domains[0].id, None):
        response = world.client.patch(path, json={"application_domain_id": identifier})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["application_domain_id"] == identifier
        assert body["application_domain_name"] == (
            next(domain.name for domain in world.domains if domain.id == identifier)
            if identifier
            else None
        )
        assert body["application_owner_id"] is None and body["is_active"] is True


@pytest.mark.parametrize("identifier", [0, -1, 2147483647, "invalid", True, "1"])
def test_rejects_unknown_or_invalid_domains_without_changing_saved_scope(
    world: World, identifier: object
) -> None:
    # A rejected association never changes saved application context.
    system = create(world, application_domain_id=world.domains[0].id)
    path = f"/source-systems/{system['id']}"
    assert (
        world.client.patch(path, json={"application_domain_id": identifier}).status_code
        == 422
    )
    assert (
        world.client.post(
            "/source-systems",
            json={
                "code": "invalid_scope",
                "name": "Invalid scope",
                "source_type": "mysql",
                "application_domain_id": identifier,
            },
        ).status_code
        == 422
    )
    assert world.client.get(path).json()["application_domain_id"] == world.domains[0].id


def test_filter_counts_pagination_options_and_authorization(world: World) -> None:
    # Exact-domain and No Application Domain filters combine before pagination.
    shared = create(world, application_domain_id=None)
    first = create(world, application_domain_id=world.domains[0].id)
    create(world, application_domain_id=world.domains[1].id)
    for value, expected in (("null", shared), (str(world.domains[0].id), first)):
        response = world.client.get(
            "/source-systems",
            params={
                "application_domain_id": value,
                "source_types": "mysql",
                "limit": 1,
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 1
        assert response.json()["items"][0]["id"] == expected["id"]
        assert (
            world.client.get(
                "/source-systems", params={"application_domain_id": value, "offset": 1}
            ).json()["items"]
            == []
        )
    assert world.client.get("/source-systems").json()["total"] == 3
    assert (
        world.client.get("/source-systems?application_domain_id=0").status_code == 422
    )
    # An ordinary reader, rather than this fixture's canonical Application Domain Owner, remains forbidden.
    reader = User(username=uuid4().hex, password="unused", email="", role="guest")
    world.db.add(reader)
    world.db.commit()
    world.actor = reader
    assert world.client.get(f"/source-systems/{first['id']}").status_code == 200
    assert (
        world.client.patch(
            f"/source-systems/{first['id']}", json={"application_domain_id": None}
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
                "application_domain_id": world.domains[0].id,
            },
        ).status_code
        == 403
    )


def test_domain_deletion_preserves_explicit_application_context(
    world: World,
) -> None:
    # Domain removal must never delete a source or silently discard its application context.
    source = create(world, application_domain_id=world.domains[0].id)
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.delete(world.domains[0])
        world.db.flush()
    assert (
        world.client.get(f"/source-systems/{source['id']}").json()[
            "application_domain_id"
        ]
        == world.domains[0].id
    )
    key = next(
        key
        for key in inspect(engine).get_foreign_keys("source_system")
        if key["constrained_columns"] == ["application_domain_id"]
    )
    assert key.get("options", {}).get("ondelete") == "RESTRICT"


def test_data_and_application_domains_remain_independent(world: World) -> None:
    # Either context may stand alone; clearing one must always preserve the other.
    data_domain = Domain(
        name="Independent data domain",
        description="Business information",
        functional_owner_id=world.actor.id,
    )
    world.db.add(data_domain)
    world.db.commit()
    system = create(
        world, data_domain_id=data_domain.id, application_domain_id=world.domains[0].id
    )
    path = f"/source-systems/{system['id']}"
    assert system["data_domain_id"] == data_domain.id
    assert system["application_domain_id"] == world.domains[0].id
    response = world.client.patch(path, json={"application_domain_id": None})
    assert response.status_code == 200
    assert response.json()["data_domain_id"] == data_domain.id
    assert response.json()["application_domain_id"] is None
    response = world.client.patch(
        path,
        json={"application_domain_id": world.domains[1].id, "data_domain_id": None},
    )
    assert response.status_code == 200
    assert response.json()["data_domain_id"] is None
    assert response.json()["application_domain_id"] == world.domains[1].id
    assert (
        world.client.get(
            "/source-systems",
            params={
                "data_domain_id": "null",
                "application_domain_id": world.domains[1].id,
            },
        ).json()["total"]
        == 1
    )
    assert (
        world.client.get(
            "/source-systems",
            params={
                "data_domain_id": data_domain.id,
                "application_domain_id": world.domains[1].id,
            },
        ).json()["total"]
        == 0
    )
