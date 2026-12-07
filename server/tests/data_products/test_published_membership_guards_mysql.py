"""Migration and concurrent publication preserve the first published interface."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data_products import publication_service, service
from app.data_products.membership import REMOVAL_FORBIDDEN_CODE
from app.data_products.model import DataProduct, DataProductAsset
from app.data_products.release_compatibility import snapshot_asset_ids
from app.data_products.schemas import DataProductUpdate
from app.domains.model import Domain
from app.users.model import User
from tests.data_products.test_product_publications_mysql import catalog
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_release_publication_concurrency_mysql import RaceCatalog


def race_catalogue(db):
    # Independent connections need committed disposable identities rather than a rollback-only fixture.
    key = uuid4().hex
    actor = User(
        username=key, password="unused", email=f"{key}@example.test", role="admin"
    )
    db.add(actor)
    db.flush()
    domain = Domain(
        name=key, description="Retention race", functional_owner_id=actor.id
    )
    db.add(domain)
    db.flush()
    product = DataProduct(
        name=key,
        definition="Protected outputs",
        type="subject-oriented",
        update_frequency="daily",
        domain_id=domain.id,
        data_product_owner_id=actor.id,
        certification_status=False,
    )
    db.add(product)
    db.flush()
    product, table, column, _doc = catalog(RaceCatalog(db, actor, actor, [product]))
    db.commit()
    return product.id, table.id, column.id, actor.id


@pytest.mark.parametrize("publish_first", [True, False])
def test_publication_and_stale_unlink_serialize_on_product_lock(
    mysql_catalogue, publish_first
):
    # Either removal completes before first publication, or publication makes the waiting removal forbidden.
    isolated, _config = mysql_catalogue
    with Session(isolated, expire_on_commit=False) as db:
        product_id, table_id, column_id, actor_id = race_catalogue(db)
        locked = publication_service.lock_product(product_id, db)
        actor = db.get(User, actor_id)
        assert actor is not None
        stale_read = Event()

        def waiting_operation():
            # Reproduce a caller whose identity map still contains the never-published Product.
            with Session(isolated, expire_on_commit=False) as other:
                cached = other.get(DataProduct, product_id)
                assert cached is not None and cached.current_published_version is None
                current_actor = other.get(User, actor_id)
                assert current_actor is not None
                stale_read.set()
                if publish_first:
                    try:
                        service.unlink_asset(
                            product_id, column_id, other, current_actor
                        )
                    except HTTPException as error:
                        other.rollback()
                        return TypeAdapter(dict[str, JsonValue]).validate_python(
                            error.detail
                        )["code"]
                    return "removed"
                return service.update_data_product(
                    product_id,
                    DataProductUpdate(status="published"),
                    other,
                    current_actor,
                ).current_published_version

        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(waiting_operation)
            assert stale_read.wait(timeout=10)
            if publish_first:
                service.update_data_product(
                    locked.id, DataProductUpdate(status="published"), db, actor
                )
                assert pending.result(timeout=20) == REMOVAL_FORBIDDEN_CODE
            else:
                service.unlink_asset(locked.id, column_id, db, actor)
                assert pending.result(timeout=20) == "1.0.0"
        db.expire_all()
        current = db.get(DataProduct, product_id)
        expected = {table_id, column_id} if publish_first else {table_id}
        assert current is not None and current.status == "published"
        assert (
            set(
                db.scalars(
                    select(DataProductAsset.asset_id).where(
                        DataProductAsset.data_product_id == product_id
                    )
                )
            )
            == expected
        )
        release = publication_service.read_release(product_id, "1.0.0", db, actor)
        assert snapshot_asset_ids(release.schema_snapshot) == expected
