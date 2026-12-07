"""Directory displays and owner searches stay bounded on the current MySQL schema."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, select

from app.core.database.session import SessionLocal, engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.domains.model import Domain
from app.main import app
from app.users import service
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database at Alembic head",
)


@pytest.fixture
def directory():
    # Seed more people than any allowed page, including retained disabled ownership.
    prefix = "directory-" + uuid4().hex
    with SessionLocal() as db:
        users = [
            User(
                username=f"{prefix}-{index:03}",
                firstname="Directory",
                lastname=f"{index:03}",
                email=f"{index}@example.test",
                password="unused",
                role="admin" if index == 0 else "guest",
                is_disabled=index == 149,
            )
            for index in range(150)
        ]
        users[148].firstname = users[148].lastname = ""
        db.add_all(users)
        db.flush()
        domain = Domain(
            name=prefix,
            description="Directory query fixture",
            functional_owner_id=users[0].id,
        )
        db.add(domain)
        db.flush()
        db.add_all(
            [
                UserDomainResponsibility(
                    user_id=user.id, domain_id=domain.id, role="steward"
                )
                for user in users[1:10]
            ]
        )
        db.commit()
        ids = [user.id for user in users]
        domain_id = domain.id
    with TestClient(app) as client:
        client.cookies.set(SESSION_COOKIE, create_session_token(ids[0]))
        try:
            yield client, ids, prefix
        finally:
            # Remove only this fixture's records and keep the migrated schema at head.
            with SessionLocal() as db, db.begin():
                db.execute(delete(Domain).where(Domain.id == domain_id))
                db.execute(delete(User).where(User.id.in_(ids)))


def test_identity_lookup_is_targeted_and_retains_disabled_owners(directory):
    # A selected owner remains readable even outside the first page or after suspension.
    client, ids, _ = directory
    response = client.get(
        "/users/identities",
        params=[
            ("ids", ids[149]),
            ("ids", ids[2]),
            ("ids", ids[149]),
            ("ids", 2147483647),
        ],
    )
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()] == [ids[2], ids[149]]
    assert set(response.json()[0]) == {
        "id",
        "username",
        "firstname",
        "lastname",
    }


def test_guest_gets_display_fields_and_admin_can_read_account_details(directory):
    # A Guest can find a colleague without reading their private account fields.
    administrator, ids, prefix = directory
    colleague_id = ids[120]
    # The directory is ordered by account ID. Address a real later page regardless of other tests' accounts.
    with SessionLocal() as db:
        offset = db.execute(
            select(func.count()).select_from(User).where(User.id < colleague_id)
        ).scalar_one()
    with TestClient(app) as guest:
        guest.cookies.set(SESSION_COOKIE, create_session_token(ids[1]))
        page = guest.get("/users", params={"offset": offset, "limit": 1})
        assert page.status_code == 200, page.text
        assert page.json() == [
            {
                "id": colleague_id,
                "username": prefix + "-120",
                "firstname": "Directory",
                "lastname": "120",
            }
        ]
        assert guest.get("/admin/users").status_code == 403
        assert guest.get("/users/search?active=false").status_code == 403
        profile = guest.get(f"/users/{colleague_id}").json()["user"]
        for field in ("email", "role", "is_disabled", "last_login_at", "updated_at"):
            assert profile[field] is None
        assert profile["username"] == prefix + "-120"
        assert (
            guest.get("/users/search", params={"search": "120@example.test"}).json()[
                "items"
            ]
            == []
        )
        assert guest.get("/auth/me").json()["email"] == "1@example.test"
    assert (
        administrator.get(f"/users/{colleague_id}").json()["user"]["email"]
        == "120@example.test"
    )


def test_legacy_directory_has_bounded_default_and_explicit_pages(directory):
    # Omitting pagination can no longer download every account, while explicit pages remain stable.
    client, _, _ = directory
    # Pagination covers the whole directory, including accounts left by other independent scenarios.
    with SessionLocal() as db:
        expected_ids = list(db.scalars(select(User.id).order_by(User.id).limit(125)))
    assert [item["id"] for item in client.get("/users").json()] == expected_ids[:25]
    response = client.get("/users?offset=25&limit=100")
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == expected_ids[25:125]
    assert client.get("/users?limit=101").status_code == 422
    assert client.get("/users?offset=-1").status_code == 422


@pytest.mark.parametrize("ids", [[], [0], [-1], list(range(1, 102))])
def test_identity_request_rejects_unbounded_or_invalid_ids(directory, ids):
    # Every identity request has a hard server-side bound independent of client batching.
    client, _, _ = directory
    assert (
        client.get(
            "/users/identities", params=[("ids", identifier) for identifier in ids]
        ).status_code
        == 422
    )


def test_identity_and_search_queries_do_not_load_responsibility_relationships(
    directory,
):
    # Measure fresh sessions so an identity-map cache cannot conceal unnecessary relationship queries.
    _, ids, prefix = directory
    statements = []

    def record(_connection, _cursor, statement, _parameters, _context, _many):
        # Count actual SQL issued only while the display service is running.
        statements.append(statement)

    # A dedicated connection excludes SQL from the application's background workers.
    with engine.connect() as connection:
        event.listen(connection, "before_cursor_execute", record)
        with SessionLocal(bind=connection) as db:
            assert len(service.get_user_identities(db, ids[:100])) == 100
        assert len(statements) == 1
        assert "user_domain_responsibility" not in statements[0]
        statements.clear()
        with SessionLocal(bind=connection) as db:
            page = service.search_user_owner_options(
                db, search=prefix, limit=20, active=True
            )
        assert len(page.items) == 20 and page.total == 149
        assert len(statements) == 2
        assert not any("user_domain_responsibility" in sql for sql in statements)


def test_remote_search_reaches_later_owners_by_username_and_excludes_disabled(
    directory,
):
    # Searching, rather than downloading the directory, reaches any enabled account by stable username.
    client, ids, prefix = directory
    response = client.get(
        "/users/search", params={"search": prefix + "-148", "limit": 20}
    )
    assert response.json()["items"] == [
        {"id": ids[148], "display_name": prefix + "-148", "email": ""}
    ]
    assert (
        client.get("/users/search", params={"search": prefix + "-149"}).json()["items"]
        == []
    )
