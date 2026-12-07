"""Real SQL and API checks for account-owned Product bookmarks."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.database.session import engine, get_db
from app.core.security import hash_password
from app.data_products.favorite_model import DataProductFavorite
from app.data_products.model import DataProduct
from app.main import app
from app.users.model import User
from tests.access_modes_fixture import PASSWORD, build_access_records

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL *_test database; run schema tests sequentially",
)


@pytest.fixture
def saved_catalogue(monkeypatch):
    # Session and bookmark commits are contained in an outer rollback, not a database reset.
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("OIDC_ENABLED", "false")
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    with engine.connect() as connection, connection.begin():
        with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
            ids = build_access_records(db)
            second = User(
                username=f"saved-{uuid4().hex}",
                email="saved@example.test",
                password=hash_password(PASSWORD),
                role="admin",
            )
            db.add(second)
            db.flush()
            ids["second_user"] = second.id
            old = app.dependency_overrides.copy()
            app.dependency_overrides[get_db] = lambda: db
            clients = [
                TestClient(app, headers={"X-Marketplace-CSRF": "1"}) for _ in range(2)
            ]
            try:
                for client, username in zip(
                    clients, [ids["username"], second.username], strict=True
                ):
                    assert (
                        client.post(
                            "/api/auth/login",
                            json={"username": username, "password": PASSWORD},
                        ).status_code
                        == 200
                    )
                yield *clients, db, ids
            finally:
                for client in clients:
                    client.close()
                app.dependency_overrides.clear()
                app.dependency_overrides.update(old)


def test_save_list_refresh_remove_are_idempotent_and_account_owned(saved_catalogue):
    # An administrator still sees only their own personal bookmarks.
    first, second, db, ids = saved_catalogue
    endpoint = f"/api/me/favorites/data-products/{ids['product']}"
    assert first.put(endpoint).status_code == 204
    assert first.put(endpoint).status_code == 204
    assert first.get("/api/me/favorites/data-products").json() == [ids["product"]]
    assert (
        second.get(
            "/api/me/favorites/data-products", params={"user_id": ids["user"]}
        ).json()
        == []
    )
    assert second.delete(endpoint).status_code == 204
    assert first.get("/api/me/favorites/data-products").json() == [ids["product"]]
    row = db.get(DataProductFavorite, (ids["user"], ids["product"]))
    assert row.created_at and row.updated_at
    assert first.delete(endpoint).status_code == 204
    assert first.delete(endpoint).status_code == 204
    assert first.get("/api/me/favorites/data-products").json() == []


@pytest.mark.parametrize("credential", [None, "invalid", "expired"])
def test_anonymous_or_invalid_credentials_cannot_use_favorites(
    saved_catalogue, credential
):
    # Public browsing never expands personal bookmark access.
    _, _, _, ids = saved_catalogue
    client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    if credential:
        client.cookies.set("marketplace_session", credential)
    assert client.get("/api/me/favorites/data-products").status_code == 401
    assert (
        client.put(f"/api/me/favorites/data-products/{ids['product']}").status_code
        == 401
    )
    assert (
        client.delete(f"/api/me/favorites/data-products/{ids['product']}").status_code
        == 401
    )
    client.close()


def test_missing_products_cannot_be_saved(saved_catalogue):
    # A forged or obsolete identifier cannot produce a false success or dangling reference.
    first, _, _, _ = saved_catalogue
    assert first.put("/api/me/favorites/data-products/2147483647").status_code == 404
    assert first.get("/api/me/favorites/data-products").json() == []


def test_product_and_user_deletion_clean_up_only_their_bookmarks(saved_catalogue):
    # Database cascades remove stale bookmarks without changing the other account's items.
    first, second, db, ids = saved_catalogue
    # Published Products are deliberately undeletable; bookmark cascades apply to unpublished drafts.
    template = db.get_one(DataProduct, ids["unclassified_product"])
    product = DataProduct(
        name="Disposable bookmarked draft",
        definition="Bookmark cascade",
        type=template.type,
        update_frequency=template.update_frequency,
        domain_id=template.domain_id,
        data_product_owner_id=template.data_product_owner_id,
        certification_status=False,
        status="design",
    )
    db.add(product)
    db.commit()
    identity = product.id
    endpoint = f"/api/me/favorites/data-products/{identity}"
    assert first.put(endpoint).status_code == 204
    assert second.put(endpoint).status_code == 204
    db.execute(delete(User).where(User.id == ids["second_user"]))
    db.commit()
    assert first.get("/api/me/favorites/data-products").json() == [identity]
    db.execute(delete(DataProduct).where(DataProduct.id == identity))
    db.commit()
    assert first.get("/api/me/favorites/data-products").json() == []
