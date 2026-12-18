"""Committed release races run only in a disposable publication-concurrency schema."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from threading import Barrier, Lock
from typing import cast
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.database.session import SessionLocal, engine
from app.data_products import publication_service as publishing
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductFamily,
    DataProductRelease,
)
from app.data_products.publication_schemas import PublishRequest
from app.domains.model import Domain
from app.users.model import User
from tests.data_products.test_product_publications_mysql import programmatic_catalog

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test")
    or "publication_concurrency" not in (engine.url.database or ""),
    reason="immutable committed race receipts require a disposable *publication_concurrency*_test schema",
)


@dataclass
class RaceCatalog:
    db: Session
    requester: User
    owner: User
    products: list[DataProduct]


@pytest.fixture
def committed_publication(committed_catalogue):
    # All publishers need real commits, but their queued reviews must stay in this module's catalogue.
    with SessionLocal() as db:
        key = uuid4().hex
        owner = User(
            username=key, email=f"{key}@example.test", password="unused", role="admin"
        )
        db.add(owner)
        db.flush()
        domain = Domain(name=key, description="", functional_owner_id=owner.id)
        db.add(domain)
        db.flush()
        product = DataProduct(
            name=key,
            definition="Race fixture",
            type="subject-oriented",
            update_frequency="daily",
            domain_id=domain.id,
            data_product_owner_id=owner.id,
            certification_status=False,
        )
        db.add(product)
        db.flush()
        world = RaceCatalog(db, owner, owner, [product])
        product, _table, _column, doc = programmatic_catalog(world)
        # Race two valid Table memberships; programmatic publication cannot expose a Column independently.
        _, _, _, other = programmatic_catalog(world)
        element = other["outputPorts"][0]["customProperties"][0]["value"]["elements"][0]
        element["logical_name"] = "other_table"
        doc["outputPorts"][0]["customProperties"][0]["value"]["elements"].append(
            element
        )
        db.execute(
            delete(DataProductAsset).where(
                DataProductAsset.data_product_id == product.id
            )
        )
        doc["id"] = str(uuid4())
        db.commit()
        yield PublishRequest(declaration=doc, confirmed=True), owner.id, doc["id"]


def test_concurrent_initial_publication_returns_one_immutable_receipt(
    monkeypatch, committed_publication
):
    request, owner_id, family_id = committed_publication
    barrier, lock = Barrier(2), Lock()
    resolve = publishing.resolve_owner
    calls = 0

    def synchronized_owner(
        document, root, db, actor, *, nominating, reference=None, reference_path=None
    ):
        nonlocal calls
        with lock:
            calls += 1
            first_attempt = calls <= 2
        if first_attempt:
            barrier.wait(timeout=15)
        return resolve(
            document,
            root,
            db,
            actor,
            nominating=nominating,
            reference=reference,
            reference_path=reference_path,
        )

    monkeypatch.setattr(publishing, "resolve_owner", synchronized_owner)

    def publish(_index):
        with SessionLocal() as db:
            actor = db.get(User, owner_id)
            assert actor is not None
            return publishing.publish(request, db, actor, channel="api")

    with ThreadPoolExecutor(max_workers=2) as pool:
        receipts = list(pool.map(publish, range(2)))
    assert receipts[0].id == receipts[1].id
    assert receipts[0].schema_snapshot == receipts[1].schema_snapshot
    with SessionLocal() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(DataProductFamily)
                .where(DataProductFamily.public_id == family_id)
            )
            == 1
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(DataProductRelease)
                .where(
                    DataProductRelease.data_product_id == receipts[0].data_product_id
                )
            )
            == 1
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(DataProductAsset)
                .where(DataProductAsset.data_product_id == receipts[0].data_product_id)
            )
            == 2
        )


def race_publications(monkeypatch, requests):
    barrier, lock = Barrier(2), Lock()
    resolve = publishing.resolve_owner
    calls = 0

    def synchronized(
        document, root, db, actor, *, nominating, reference=None, reference_path=None
    ):
        nonlocal calls
        with lock:
            calls += 1
            first_attempt = calls <= 2
        if first_attempt:
            barrier.wait(timeout=15)
        return resolve(
            document,
            root,
            db,
            actor,
            nominating=nominating,
            reference=reference,
            reference_path=reference_path,
        )

    monkeypatch.setattr(publishing, "resolve_owner", synchronized)

    def apply(item):
        request, owner_id = item
        with SessionLocal() as db:
            actor = db.get(User, owner_id)
            assert actor is not None
            try:
                return publishing.publish(request, db, actor, channel="api"), None
            except HTTPException as error:
                return None, error

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(apply, requests))


def test_different_families_publication_race_has_exactly_one_winner(
    monkeypatch, committed_publication
):
    request, owner_id, public_id = committed_publication
    with SessionLocal() as db:
        key = uuid4().hex
        other = User(
            username=key,
            email=f"{key}@example.test",
            password="unused",
            role="admin",
        )
        db.add(other)
        db.commit()
        other_id, other_username = other.id, other.username
    second = deepcopy(request.declaration)
    second["id"] = str(uuid4())
    second["team"]["members"][0]["username"] = other_username
    results = race_publications(
        monkeypatch,
        [
            (request, owner_id),
            (PublishRequest(declaration=second, confirmed=True), other_id),
        ],
    )
    winners = [receipt for receipt, _error in results if receipt is not None]
    assert len(winners) == 1
    [error] = [error for _receipt, error in results if error is not None]
    assert error.status_code in {409, 422}
    with SessionLocal() as db:
        families = list(
            db.scalars(
                select(DataProductFamily).where(
                    DataProductFamily.public_id.in_([public_id, second["id"]])
                )
            )
        )
        assert len(families) == 1
        rows = list(
            db.scalars(
                select(DataProductAsset).where(
                    DataProductAsset.data_product_id == winners[0].data_product_id
                )
            )
        )
        assert len(rows) == 2 and {row.family_id for row in rows} == {
            winners[0].family_id
        }
        assert (
            db.scalar(
                select(func.count())
                .select_from(DataProductRelease)
                .where(
                    DataProductRelease.family_id.in_([family.id for family in families])
                )
            )
            == 1
        )


def test_same_family_patch_and_new_major_race_preserves_both_memberships(
    monkeypatch, committed_publication
):
    request, owner_id, _public_id = committed_publication
    with SessionLocal() as db:
        actor = db.get(User, owner_id)
        assert actor is not None
        first = publishing.publish(request, db, actor, channel="api")
    patch = deepcopy(request.declaration)
    patch["version"] = "1.0.1"
    patch["description"]["purpose"] = "Clarified concurrent v1 release"
    major = deepcopy(request.declaration)
    major["version"] = "2.0.0"
    results = race_publications(
        monkeypatch,
        [
            (
                PublishRequest(
                    declaration=patch,
                    data_product_id=first.data_product_id,
                    expected_current_version="1.0.0",
                    confirmed=True,
                ),
                owner_id,
            ),
            (
                PublishRequest(
                    declaration=major,
                    family_id=first.family_id,
                    predecessor_id=first.data_product_id,
                    confirmed=True,
                ),
                owner_id,
            ),
        ],
    )
    (patch_receipt, patch_error), (major_receipt, major_error) = results
    # If the successor commits first, family-wide version ordering rejects the older patch.
    assert major_receipt is not None and major_error is None, major_error
    if patch_error is None:
        assert patch_receipt is not None and patch_receipt.version == "1.0.1"
        expected_predecessor_version = "1.0.1"
    else:
        assert patch_receipt is None
        assert patch_error.status_code == 409
        # Publication validation returns a structured detail through the HTTP exception.
        detail = cast(object, patch_error.detail)
        assert isinstance(detail, dict)
        assert detail["code"] == "VERSION_PROGRESSION"
        expected_predecessor_version = "1.0.0"

    with SessionLocal() as db:
        products = list(
            db.scalars(
                select(DataProduct)
                .where(DataProduct.family_id == first.family_id)
                .order_by(DataProduct.major_version)
            )
        )
        assert [product.current_published_version for product in products] == [
            expected_predecessor_version,
            "2.0.0",
        ]
        memberships = list(
            db.scalars(
                select(DataProductAsset).where(
                    DataProductAsset.family_id == first.family_id
                )
            )
        )
        assert len(memberships) == 4
        assert {row.data_product_id for row in memberships} == {
            product.id for product in products
        }


def test_predecessor_guard_uses_current_read_after_old_authentication_snapshot(
    committed_publication,
):
    # A request can retain old ORM observations before another publisher commits a patch.
    request, owner_id, _public_id = committed_publication
    with SessionLocal() as initial_db:
        owner = initial_db.get(User, owner_id)
        assert owner is not None
        first = publishing.publish(request, initial_db, owner, channel="api")
    with SessionLocal() as stale_db:
        actor = stale_db.get(User, owner_id)
        assert actor is not None
        assert (
            stale_db.scalar(
                select(DataProductRelease.version).where(
                    DataProductRelease.id == first.id
                )
            )
            == "1.0.0"
        )
        patch = deepcopy(request.declaration)
        patch["version"] = "1.0.1"
        patch["description"]["purpose"] = "Fresh concurrent predecessor purpose"
        with SessionLocal() as patch_db:
            patch_actor = patch_db.get(User, owner_id)
            assert patch_actor is not None
            updated = publishing.publish(
                PublishRequest(
                    declaration=patch,
                    data_product_id=first.data_product_id,
                    expected_current_version="1.0.0",
                    confirmed=True,
                ),
                patch_db,
                patch_actor,
                channel="api",
            )
        major = deepcopy(request.declaration)
        major["version"] = "2.0.0"
        result = publishing.publish(
            PublishRequest(
                declaration=major,
                family_id=first.family_id,
                predecessor_id=first.data_product_id,
                confirmed=True,
            ),
            stale_db,
            actor,
            channel="api",
        )
        assert result.predecessor_release_id == updated.id
