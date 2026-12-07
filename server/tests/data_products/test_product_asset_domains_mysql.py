"""Exercise Product governance with real MySQL transactions and the public services."""

from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.assets.history_service import finalize_history_unit, stage_existing_many
from app.assets.model import Asset, AssetType
from app.audit.service import set_audit_actor
from app.core.database.session import engine
from app.data_products import service
from app.data_products.membership import stage_memberships
from app.data_products.model import DataProduct, DataProductAsset
from app.data_products.schemas import DataProductCreate, DataProductUpdate
from app.domains.model import Domain
from app.source_systems.model import SourceSystem
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test configuration",
)


@pytest.fixture
def world(mysql_catalogue):
    # Own every row inside this module's disposable catalogue, never the browsable demo.
    isolated, _ = mysql_catalogue
    with Session(isolated, expire_on_commit=False) as db:
        admin = User(
            username=uuid4().hex, email=uuid4().hex, password="unused", role="admin"
        )
        db.add(admin)
        db.flush()
        domains = [
            Domain(
                name=uuid4().hex,
                description="Test governance",
                functional_owner_id=admin.id,
            )
            for _ in range(2)
        ]
        db.add_all(domains)
        db.flush()
        sources = [
            SourceSystem(
                code=uuid4().hex,
                name=uuid4().hex,
                source_type="mysql",
                data_domain_id=domain.id,
            )
            for domain in domains
        ]
        db.add_all(sources)
        db.flush()
        table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        assert table_type is not None
        assets = [
            Asset(
                name=uuid4().hex,
                asset_type_id=table_type.id,
                source_system_id=source.id if source else None,
            )
            for source in [*sources, None]
        ]
        product = DataProduct(
            name=uuid4().hex,
            definition="Domain-owned output",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=admin.id,
            domain_id=domains[0].id,
            certification_status=False,
            status="build",
        )
        db.add_all([*assets, product])
        db.commit()
        yield db, admin, domains, assets, product


def test_admin_direct_links_and_retries_require_same_domain(world):
    # Administrator authority cannot add foreign or unassigned Assets; valid retries remain idempotent.
    db, admin, _domains, assets, product = world
    own, foreign, unassigned = assets
    for asset in (foreign, unassigned):
        with pytest.raises(HTTPException) as error:
            service.link_asset(product.id, asset.id, db, admin)
        assert error.value.status_code == 422
        db.rollback()
    linked, created = service.link_asset(product.id, own.id, db, admin)
    repeated, duplicated = service.link_asset(product.id, own.id, db, admin)
    assert created and not duplicated and linked.id == repeated.id


def test_failed_creation_is_atomic_and_staging_cannot_bypass_governance(world):
    # A rejected output must leave no partial Product, family or membership behind.
    db, admin, domains, assets, product = world
    before = db.scalar(select(func.count()).select_from(DataProduct))
    with pytest.raises(HTTPException) as error:
        service.create_data_product(
            DataProductCreate(
                name=uuid4().hex,
                definition="Rejected foreign output",
                type="subject-oriented",
                update_frequency="daily",
                data_product_owner_id=admin.id,
                domain_id=domains[0].id,
                certification_status=False,
                status="build",
                exposed_asset_ids=[assets[1].id],
            ),
            db,
            admin,
        )
    assert error.value.status_code == 422
    assert db.scalar(select(func.count()).select_from(DataProduct)) == before
    with pytest.raises(HTTPException):
        stage_memberships(db, product, [assets[1].id], replace=False)
    db.rollback()
    assert not db.scalar(
        select(DataProductAsset.id).where(
            DataProductAsset.data_product_id == product.id
        )
    )


def test_product_domain_move_cannot_orphan_existing_outputs(world):
    # Moving a draft Product rechecks its retained outputs against the proposed domain.
    db, admin, domains, assets, product = world
    service.link_asset(product.id, assets[0].id, db, admin)
    with pytest.raises(HTTPException) as error:
        service.update_data_product(
            product.id, DataProductUpdate(domain_id=domains[1].id), db, admin
        )
    assert error.value.status_code == 422
    assert db.get_one(DataProduct, product.id).domain_id == domains[0].id


def test_excluded_assets_remain_in_existing_memberships_but_not_new_selection(world):
    # Excluding a Source subtree must not hide an existing Product's retained output.
    db, admin, domains, assets, product = world
    linked_asset = assets[0]
    association, _ = service.link_asset(product.id, linked_asset.id, db, admin)
    membership_id = association.id
    unlinked = Asset(
        name=uuid4().hex,
        asset_type_id=linked_asset.asset_type_id,
        source_system_id=linked_asset.source_system_id,
    )
    db.add(unlinked)
    db.commit()
    set_audit_actor(db, admin)
    stage_existing_many(db, [linked_asset, unlinked])
    linked_asset.scan_eligible = unlinked.scan_eligible = False
    finalize_history_unit(db)
    db.commit()
    db.expire_all()

    page = service.list_linked_assets(
        product.id,
        db,
        search="",
        asset_type_id=None,
        source_system_id=None,
        status=None,
        offset=0,
        limit=25,
    )
    assert page.total == 1
    assert page.items[0].id == membership_id
    assert page.items[0].asset.id == linked_asset.id
    assert page.items[0].asset.scan_eligible is False
    assert (
        service.list_available_assets(
            None,
            db,
            search="",
            asset_type_id=None,
            source_system_id=None,
            status=None,
            offset=0,
            limit=25,
            domain_id=domains[0].id,
        ).total
        == 0
    )


def test_picker_shows_allocations_without_allowing_other_family_reuse(world):
    # Discovery explains existing allocations; only the owning family can reuse them.
    db, admin, domains, assets, product = world
    own = assets[0]
    prefix = f"picker_{uuid4().hex}"
    own.name = f"{prefix}_own"
    allocated, free, archived = [
        Asset(
            name=f"{prefix}_{suffix}",
            asset_type_id=own.asset_type_id,
            source_system_id=own.source_system_id,
            status="archived" if suffix == "archived" else "active",
        )
        for suffix in ("allocated", "free", "archived")
    ]
    other = DataProduct(
        name=uuid4().hex,
        definition="Another independent family",
        type="subject-oriented",
        update_frequency="daily",
        data_product_owner_id=admin.id,
        domain_id=domains[0].id,
        certification_status=False,
        status="build",
    )
    db.add_all([allocated, free, archived, other])
    db.commit()
    service.link_asset(product.id, own.id, db, admin)
    service.link_asset(other.id, allocated.id, db, admin)
    successor = DataProduct(
        name=uuid4().hex,
        definition="Same-family reuse",
        type="subject-oriented",
        update_frequency="daily",
        data_product_owner_id=admin.id,
        domain_id=domains[0].id,
        family_id=product.family_id,
        predecessor_id=product.id,
        major_version=2,
        certification_status=False,
        status="build",
    )
    db.add(successor)
    db.commit()

    def discover(product_id, *, search=prefix, offset=0, limit=25):
        return service.list_available_assets(
            product_id,
            db,
            domain_id=domains[0].id,
            search=search,
            asset_type_id=own.asset_type_id,
            source_system_id=own.source_system_id,
            status=None,
            offset=offset,
            limit=limit,
        )

    independent = discover(None)
    assert independent.total == 3
    assert {item.id: item.membership_allowed for item in independent.items} == {
        allocated.id: False,
        free.id: True,
        own.id: False,
    }
    sibling = discover(successor.id)
    assert {item.id: item.membership_allowed for item in sibling.items} == {
        allocated.id: False,
        free.id: True,
        own.id: True,
    }
    current = discover(product.id)
    assert current.total == 2
    assert own.id not in {item.id for item in current.items}
    searched = discover(None, search=f"{prefix}_allocated", limit=1)
    assert searched.total == 1
    assert searched.items[0].membership_allowed is False
    paged = discover(None, offset=1, limit=1)
    assert paged.total == 3
    assert len(paged.items) == 1
    with pytest.raises(HTTPException) as conflict:
        service.link_asset(successor.id, allocated.id, db, admin)
    assert conflict.value.status_code == 409
    db.rollback()
