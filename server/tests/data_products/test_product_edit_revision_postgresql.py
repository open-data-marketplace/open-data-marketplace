"""Protect ordinary Product editing across independent PostgreSQL transactions."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import Header
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.data_products.model import DataProduct
from app.domains.model import Domain
from app.main import app
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL test database",
)


@pytest.fixture
def editors(committed_catalogue: Engine, monkeypatch: pytest.MonkeyPatch):
    # Commit the fixture so every request sees the same Product through its own connection.
    suffix = uuid4().hex
    with Session(committed_catalogue, expire_on_commit=False) as db:
        first = User(
            username=f"editor-a-{suffix}",
            password="unused",
            email=f"a-{suffix}@example.test",
            role="admin",
        )
        second = User(
            username=f"editor-b-{suffix}",
            password="unused",
            email=f"b-{suffix}@example.test",
            role="guest",
        )
        outsider = User(
            username=f"reader-{suffix}",
            password="unused",
            email=f"reader-{suffix}@example.test",
            role="guest",
        )
        db.add_all([first, second, outsider])
        db.flush()
        domain = Domain(name=suffix, description="", functional_owner_id=first.id)
        db.add(domain)
        db.flush()
        # Give the second editor domain stewardship without platform ownership privileges.
        db.add(
            UserDomainResponsibility(
                user_id=second.id, domain_id=domain.id, role="steward"
            )
        )
        product = DataProduct(
            name=f"Draft {suffix}",
            definition="Original definition",
            type="subject-oriented",
            update_frequency="daily",
            status="build",
            domain_id=domain.id,
            data_product_owner_id=second.id,
            certification_status=False,
        )
        db.add(product)
        db.commit()

    def request_db() -> Iterator[Session]:
        # Give each API call the same transaction lifetime as a real browser request.
        with Session(committed_catalogue) as db:
            yield db

    def actor(x_editor: int = Header()) -> User:
        # Substitute authentication only; Product ownership and write policies still run.
        with Session(committed_catalogue) as db:
            return db.get_one(User, x_editor)

    monkeypatch.setitem(app.dependency_overrides, get_db, request_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, actor)
    return product.id, first.id, second.id, outsider.id


def test_two_editors_recover_without_reverting_any_metadata(editors):
    # An older snapshot cannot write even when its changed fields do not overlap.
    product_id, first, second, outsider = editors
    root = f"/data-products/{product_id}"
    update = f"{root}/ui-updates"
    a, b = (
        TestClient(app, headers={"X-Editor": str(first)}),
        TestClient(app, headers={"X-Editor": str(second)}),
    )
    original = a.get(root).json()
    original_b = b.get(root).json()
    assert original_b["last_updated"] == original["last_updated"]
    revision = {"If-Match": f'"{original["last_updated"]}"'}
    assert a.put(update, json={"definition": "Missing revision"}).status_code == 428
    saved = a.put(update, headers=revision, json={"definition": "Editor A"})
    assert saved.status_code == 200, saved.text
    assert (
        b.put(update, headers=revision, json={"update_frequency": "weekly"}).status_code
        == 412
    )

    denied = TestClient(app, headers={"X-Editor": str(outsider)}).put(
        update, headers=revision, json={"definition": "Unauthorized"}
    )
    assert denied.status_code == 403
    latest = b.get(root).json()
    assert latest["definition"] == "Editor A"
    assert latest["update_frequency"] == "daily"
    assert latest["last_updated"] != original["last_updated"]
    latest_revision = {"If-Match": f'"{latest["last_updated"]}"'}
    assert (
        b.put(
            update, headers=latest_revision, json={"data_product_owner_id": outsider}
        ).status_code
        == 403
    )
    assert (
        b.put(update, headers=latest_revision, json={"definition": None}).status_code
        == 422
    )
    retried = b.put(
        update, headers=latest_revision, json={"update_frequency": "weekly"}
    )
    assert retried.status_code == 200, retried.text
    persisted = a.get(root).json()
    assert (persisted["definition"], persisted["update_frequency"]) == (
        "Editor A",
        "weekly",
    )
    assert persisted["data_product_owner_id"] == second


def test_simultaneous_same_field_writes_only_allow_one_winner(editors):
    # Two overlapping saves exercise the lock and the revision comparison together.
    product_id, first, second, _ = editors
    root = f"/data-products/{product_id}"
    a, b = (
        TestClient(app, headers={"X-Editor": str(first)}),
        TestClient(app, headers={"X-Editor": str(second)}),
    )
    original = a.get(root).json()
    assert b.get(root).json()["last_updated"] == original["last_updated"]
    revision = {"If-Match": f'"{original["last_updated"]}"'}
    ready = Barrier(2)

    def submit(client: TestClient, definition: str):
        # Start both independent requests from the same displayed revision.
        ready.wait(timeout=10)
        return client.put(
            f"{root}/ui-updates", headers=revision, json={"definition": definition}
        )

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = [
            workers.submit(submit, a, "Editor A"),
            workers.submit(submit, b, "Editor B"),
        ]
        responses = [result.result(timeout=30) for result in results]
    assert sorted(response.status_code for response in responses) == [200, 412]
    winner = next(
        response.json() for response in responses if response.status_code == 200
    )
    assert a.get(root).json()["definition"] == winner["definition"]
