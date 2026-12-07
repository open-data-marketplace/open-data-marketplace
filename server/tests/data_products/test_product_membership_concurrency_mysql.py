"""Asset-local database claims serialize competing Product families on real MySQL."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from uuid import uuid4

import pytest
from sqlalchemy import delete, insert, select
from sqlalchemy.exc import DBAPIError

from app.assets.model import Asset, AssetType
from app.core.database.session import SessionLocal
from app.data_products import service
from app.data_products.membership import lock_membership_assets
from app.data_products.model import DataProduct, DataProductAsset, DataProductFamily
from app.domains.model import Domain
from app.source_systems.model import SourceSystem
from app.users.model import User
from tests.asset_history_fixtures import delete_test_assets
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence

pytestmark = persistence.pytestmark


@pytest.fixture
def committed_catalog():
    with SessionLocal() as db:
        key = uuid4().hex
        user = User(
            username=key, email=f"{key}@example.test", password="unused", role="admin"
        )
        db.add(user)
        db.flush()
        domain = Domain(name=key, description="", functional_owner_id=user.id)
        db.add(domain)
        db.flush()
        fields = {
            "name": key,
            "definition": "Concurrency fixture",
            "domain_id": domain.id,
            "data_product_owner_id": user.id,
            "type": "subject-oriented",
            "update_frequency": "daily",
            "certification_status": False,
        }
        first = DataProduct(**fields)
        other = DataProduct(**fields)
        db.add_all([first, other])
        db.flush()
        second = DataProduct(
            **fields,
            family_id=first.family_id,
            major_version=2,
            predecessor_id=first.id,
        )
        table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        assert table_type is not None
        # Concurrent family claims still require an explicitly same-domain Source System.
        source = SourceSystem(
            code=key, name=key, source_type="mysql", data_domain_id=domain.id
        )
        db.add(source)
        db.flush()
        asset = Asset(name=key, asset_type_id=table_type.id, source_system_id=source.id)
        db.add_all([second, asset])
        db.commit()
        ids = (first.id, second.id, other.id)
        yield ids, asset.id, user.id
        # No release history is created by these membership-only concurrency fixtures.
        db.execute(
            delete(DataProductAsset).where(DataProductAsset.data_product_id.in_(ids))
        )
        db.execute(delete(DataProduct).where(DataProduct.id == second.id))
        db.execute(delete(DataProduct).where(DataProduct.id.in_([first.id, other.id])))
        db.execute(
            delete(DataProductFamily).where(
                DataProductFamily.id.in_([first.family_id, other.family_id])
            )
        )
        delete_test_assets(db.connection(), [asset.id])
        db.execute(delete(SourceSystem).where(SourceSystem.id == source.id))
        db.execute(delete(Domain).where(Domain.id == domain.id))
        db.execute(delete(User).where(User.id == user.id))
        db.commit()


@pytest.mark.parametrize("same_family", [True, False])
def test_database_serializes_family_exclusivity(committed_catalog, same_family):
    products, asset_id, _user_id = committed_catalog
    barrier = Barrier(2)

    def link(product_id):
        with SessionLocal() as db:
            barrier.wait(timeout=10)
            try:
                db.execute(
                    insert(DataProductAsset).values(
                        data_product_id=product_id, asset_id=asset_id
                    )
                )
                db.commit()
                return True
            except DBAPIError:
                db.rollback()
                return False

    target = products[1] if same_family else products[2]
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(link, [products[0], target]))
    assert sum(outcomes) == (2 if same_family else 1)
    with SessionLocal() as db:
        families = set(
            db.scalars(
                select(DataProductAsset.family_id).where(
                    DataProductAsset.asset_id == asset_id
                )
            )
        )
        assert len(families) == 1
        asset = db.get(Asset, asset_id)
        assert asset is not None
        assert asset.product_family_id == next(iter(families))


def test_service_same_pair_concurrent_link_is_idempotent(committed_catalog):
    products, asset_id, user_id = committed_catalog
    barrier = Barrier(2)

    def link(_index):
        with SessionLocal() as db:
            actor = db.get(User, user_id)
            assert actor is not None
            barrier.wait(timeout=10)
            result, created = service.link_asset(products[0], asset_id, db, actor)
            return result.id, created

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(link, [0, 1]))
    assert outcomes[0][0] == outcomes[1][0]
    assert sum(created for _identity, created in outcomes) == 1


def test_current_claim_lock_and_unlink_ignore_stale_read_snapshot(committed_catalog):
    products, asset_id, _user_id = committed_catalog
    with SessionLocal() as reader:
        assert (
            reader.scalar(select(Asset.product_family_id).where(Asset.id == asset_id))
            is None
        )
        family_id = reader.scalar(
            select(DataProduct.family_id).where(DataProduct.id == products[0])
        )
        assert family_id is not None
        with SessionLocal() as writer:
            for product_id in products[:2]:
                writer.execute(
                    insert(DataProductAsset).values(
                        data_product_id=product_id, asset_id=asset_id
                    )
                )
            writer.commit()
        # Family claims are read under locks, not from the older membership snapshot.
        locked = lock_membership_assets(reader, family_ids=[family_id])
        assert [asset.id for asset in locked] == [asset_id]
        reader.execute(
            delete(DataProductAsset).where(
                DataProductAsset.data_product_id == products[0],
                DataProductAsset.asset_id == asset_id,
            )
        )
        reader.commit()
    with SessionLocal() as db:
        assert (
            db.scalar(select(Asset.product_family_id).where(Asset.id == asset_id))
            == family_id
        )
        assert list(
            db.scalars(
                select(DataProductAsset.data_product_id).where(
                    DataProductAsset.asset_id == asset_id
                )
            )
        ) == [products[1]]


@pytest.mark.parametrize("rollback", [False, True])
def test_final_unlink_serializes_transfer_and_rollback(committed_catalog, rollback):
    products, asset_id, _user_id = committed_catalog
    with SessionLocal() as db:
        db.execute(
            insert(DataProductAsset).values(
                data_product_id=products[0], asset_id=asset_id
            )
        )
        db.commit()
    deleting = Event()
    allow_commit = Event()

    def unlink():
        with SessionLocal() as db:
            db.execute(
                delete(DataProductAsset).where(DataProductAsset.asset_id == asset_id)
            )
            deleting.set()
            assert allow_commit.wait(timeout=10)
            if rollback:
                db.rollback()
            else:
                db.commit()

    def transfer():
        assert deleting.wait(timeout=10)
        with SessionLocal() as db:
            try:
                db.execute(
                    insert(DataProductAsset).values(
                        data_product_id=products[2], asset_id=asset_id
                    )
                )
                db.commit()
                return True
            except DBAPIError:
                db.rollback()
                return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        removing = pool.submit(unlink)
        assert deleting.wait(timeout=10)
        acquiring = pool.submit(transfer)
        allow_commit.set()
        removing.result(timeout=15)
        assert acquiring.result(timeout=15) is not rollback
    with SessionLocal() as db:
        membership = db.scalar(
            select(DataProductAsset).where(DataProductAsset.asset_id == asset_id)
        )
        assert membership is not None
        assert membership.data_product_id == (products[0] if rollback else products[2])
