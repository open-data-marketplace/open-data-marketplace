"""Rollback-isolated product composition and association checks on PostgreSQL."""

from collections import Counter
from collections.abc import Generator
from dataclasses import dataclass, replace
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets.model import Asset, AssetType
from app.assets.service import _utcnow
from app.business_terms.models.term import BusinessTerm
from app.core.database.base import Base
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.data_products.schemas import DataProductWrite
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.service import apply_source_default_assignments
from app.use_cases.model import UseCase
from app.users.model import User
from scripts import seed_data_products as product_seeder
from scripts.reference_data_products import DISCLAIMER, PRODUCTS
from scripts.seed_data_products import REFERENCE_ASSET_KEY, seed_products
from scripts.seed_reference_data import seed
from tests.publication_fixture import complete_fixture_output_inventory
from tests.scripts.seed_support import seed_policy_administrator

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


@dataclass
class World:
    db: Session
    code: str
    run_id: int
    source_id: int


def test_seed_preserves_existing_same_family_shared_membership(world):
    seed_products(world.db, world.code, world.run_id)
    with world.db.begin():
        product = world.db.scalar(
            select(DataProduct)
            .where(DataProduct.definition.contains(DISCLAIMER))
            .order_by(DataProduct.id)
        )
        asset_id = world.db.scalar(
            select(DataProductAsset.asset_id).where(
                DataProductAsset.data_product_id == product.id
            )
        )
        sibling = DataProduct(
            name="Separate major sharing a demo output",
            definition="Sharing fixture",
            type=product.type,
            update_frequency=product.update_frequency,
            domain_id=product.domain_id,
            data_product_owner_id=product.data_product_owner_id,
            family_id=product.family_id,
            major_version=2,
            predecessor_id=product.id,
            certification_status=False,
        )
        world.db.add(sibling)
        world.db.flush()
        world.db.add(DataProductAsset(data_product_id=sibling.id, asset_id=asset_id))
        world.db.flush()
        sibling_id = sibling.id
    seed_products(world.db, world.code, world.run_id)
    assert set(
        world.db.scalars(
            select(DataProductAsset.data_product_id).where(
                DataProductAsset.asset_id == asset_id
            )
        )
    ) == {product.id, sibling_id}


@pytest.fixture
def world(migration_catalogue, catalogue_routing) -> Generator[World, None, None]:
    # Each seed scenario owns a fresh catalogue so rolled-back inventory cannot build up between publications.
    with (
        catalogue_routing(migration_catalogue),
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
            autoflush=False,
        ) as db,
    ):
        try:
            seed(db)
            code = uuid4().hex
            with db.begin():
                source = SourceSystem(
                    code=code, name=code, source_type="mysql", is_active=True
                )
                db.add(source)
                db.flush()
                # Partition synthetic inventory by actual Source System governance.
                from scripts.seed_reference_data import DOMAINS

                domain_ids = {
                    item.key: db.scalars(
                        select(Domain.id).where(Domain.name == item.name)
                    ).one()
                    for item in DOMAINS
                }
                source.data_domain_id = domain_ids["customer"]
                sources = {"customer": source}
                for item in DOMAINS[1:]:
                    domain_source = SourceSystem(
                        code=f"{code}-{item.key}",
                        name=f"{code}-{item.key}",
                        source_type="mysql",
                        is_active=True,
                        data_domain_id=domain_ids[item.key],
                    )
                    db.add(domain_source)
                    sources[item.key] = domain_source
                db.flush()
                table_domains = [
                    p.domain_key for p in PRODUCTS for _ in range(p.asset_count)
                ] + ["customer"] * 3
                start = _utcnow() - timedelta(seconds=1)
                run = SourceSystemSyncRun(
                    source_system_id=source.id,
                    trigger_type="manual",
                    status="succeeded",
                    started_at=start,
                    completed_at=_utcnow(),
                )
                db.add(run)
                types = {
                    code: db.scalars(
                        select(AssetType).where(AssetType.code == code)
                    ).one()
                    for code in (
                        "table",
                        "column",
                        "database",
                        "schema",
                        "catalog",
                        "view",
                        "file",
                        "dashboard",
                    )
                }
                db.add_all(
                    Asset(
                        asset_type=types["table" if i < 50 else "column"],
                        name=f"customer_{i:03}",
                        origin="discovered",
                        status="active",
                        source_system_id=sources[
                            table_domains[i] if i < 50 else "customer"
                        ].id,
                        external_qualified_name=f"demo.customer_{i:03}",
                        last_seen_at=_utcnow(),
                        metadata_json={
                            REFERENCE_ASSET_KEY: "1",
                            "primary_key": None,
                            "foreign_keys": [],
                            "indexes": [],
                            "constraints": [],
                        }
                        if i < 50
                        else {},
                    )
                    for i in range(60)
                )
                db.add_all(
                    Asset(
                        asset_type=types[code],
                        name=code,
                        origin="discovered",
                        source_system_id=source.id,
                        external_qualified_name=f"demo.{code}",
                        last_seen_at=_utcnow(),
                    )
                    for code in (
                        "database",
                        "schema",
                        "catalog",
                        "view",
                        "file",
                        "dashboard",
                    )
                )
                db.flush()
                # Synthetic outputs carry typed physical Columns and completed inventory evidence.
                for table in list(
                    db.scalars(
                        select(Asset).where(Asset.asset_type_id == types["table"].id)
                    )
                ):
                    complete_fixture_output_inventory(db, table)
                # Include the additional physical Columns in the seed's inventory accounting.
                for column in db.scalars(
                    select(Asset).where(Asset.asset_type_id == types["column"].id)
                ):
                    column.metadata_json = {
                        **(column.metadata_json or {}),
                        REFERENCE_ASSET_KEY: "1",
                    }
            yield World(db, code, run.id, source.id)
        finally:
            db.close()
            transaction.rollback()


def snapshot(db: Session) -> dict[str, list]:
    result = {
        name: list(
            db.execute(
                select(Base.metadata.tables[name]).order_by(
                    Base.metadata.tables[name].c.id
                )
            )
        )
        for name in (
            "data_product",
            "data_product_release",
            "data_product_asset",
            "data_product_business_term",
            "data_product_use_case",
            "business_term",
            "business_term_revision",
            "business_term_relationship",
            "users",
            "use_case",
        )
    }
    db.rollback()
    return result


def test_fresh_combined_seeds_preserve_planned_product_lifecycles(
    world: World,
) -> None:
    """The complete example catalogue keeps both reference and domain Product lifecycles."""
    from scripts.reference_domain_data_products import PRODUCTS as DOMAIN_PRODUCTS
    from scripts.reference_domain_data_products import PUBLISHED_PRODUCT_KEYS
    from scripts.seed_application_domains_and_daps import seed as seed_daps
    from scripts.seed_dap_technical_assets import seed as seed_technical_assets
    from scripts.seed_domain_data_products import seed as seed_domain_products

    seed_products(world.db, world.code, world.run_id)
    seed_policy_administrator(world.db)
    seed_daps(world.db)
    seed_technical_assets(world.db)
    seed_domain_products(world.db)
    expected_statuses = Counter({"published": 6, "design": 4, "build": 3, "retired": 2})
    expected_statuses.update(
        "published" if product.key in PUBLISHED_PRODUCT_KEYS else product.initial_status
        for product in DOMAIN_PRODUCTS
    )
    assert Counter(world.db.scalars(select(DataProduct.status))) == expected_statuses
    # Both seed families use only tables and reserve distinct assets for unrelated Products.
    links = list(world.db.scalars(select(DataProductAsset)))
    expected_outputs = sum(product.asset_count for product in PRODUCTS) + sum(
        len(product.technical_tables) for product in DOMAIN_PRODUCTS
    )
    assert len(links) == len({link.asset_id for link in links}) == expected_outputs
    assert all(link.asset.asset_type.code == "table" for link in links)


def test_seed_all_products_links_counts_statuses_and_stable_repeat(
    world: World,
) -> None:
    db = world.db
    result = seed_products(db, world.code, world.run_id)
    assert result.products == 15
    assert result.asset_links == 47
    assert result.use_case_links == sum(len(p.use_cases) for p in PRODUCTS)
    assert result.business_term_links == sum(len(p.terms) for p in PRODUCTS)
    assert len({a.asset_id for a in result.allocations}) == 47
    assert Counter(a.asset_type for a in result.allocations) == {"table": 47}
    assert dict(result.availability) == {
        "total_discovered": 116,
        "already_allocated": 0,
        "eligible_unallocated": 50,
        "unsupported": 66,
        "excluded": 0,
    }
    products = list(db.scalars(select(DataProduct)))
    assert Counter(p.status for p in products) == {
        "published": 6,
        "design": 4,
        "build": 3,
        "retired": 2,
    }
    for product in products:
        definition = next(d for d in PRODUCTS if d.name == product.name)
        assert product.definition == f"{definition.description}\n\n{DISCLAIMER}"
        assert not product.certification_status
        domain = db.get(Domain, product.domain_id)
        assert domain is not None
        assert product.data_product_owner_id == domain.functional_owner_id
        assert product.created_at and product.updated_at
        # Every persisted output is governed by the same domain as its Product.
        assert all(
            link.asset.source_system is not None
            and link.asset.source_system.data_domain_id == product.domain_id
            for link in db.scalars(
                select(DataProductAsset).where(
                    DataProductAsset.data_product_id == product.id
                )
            )
        )
        assert (
            len(
                list(
                    db.scalars(
                        select(DataProductAsset).where(
                            DataProductAsset.data_product_id == product.id
                        )
                    )
                )
            )
            == definition.asset_count
        )
        assert {
            case.name
            for case in db.scalars(
                select(UseCase)
                .join(DataProductUseCase, DataProductUseCase.use_case_id == UseCase.id)
                .where(DataProductUseCase.data_product_id == product.id)
            )
        } == set(definition.use_cases)
        assert {
            term.name
            for term in db.scalars(
                select(BusinessTerm)
                .join(DataProductBusinessTerm)
                .where(DataProductBusinessTerm.data_product_id == product.id)
            )
        } == set(definition.terms)
    before = snapshot(db)
    repeated = seed_products(db, world.code, world.run_id)
    assert (
        repeated.products,
        repeated.asset_links,
        repeated.use_case_links,
        repeated.business_term_links,
    ) == (0, 0, 0, 0)
    assert all(a.reason == "preserved" for a in repeated.allocations)
    assert snapshot(db) == before


def test_reference_products_preserve_catalogue_links_with_amlr_namesakes(
    world: World,
) -> None:
    # AMLR's Customer must coexist with the reference Products' original vocabulary.
    from scripts.seed_amlr import seed as seed_amlr

    db = world.db
    result = seed_amlr(db)
    original_customer_id = db.scalars(
        select(BusinessTerm.id)
        .join(Glossary)
        .where(
            Glossary.name == "Customer & Party",
            BusinessTerm.name == "Customer",
        )
    ).one()
    amlr_customer_id = result.native_ids["customer"]
    assert amlr_customer_id != original_customer_id
    db.rollback()

    seed_products(db, world.code, world.run_id)
    linked_ids = set(db.scalars(select(DataProductBusinessTerm.business_term_id)))
    assert original_customer_id in linked_ids
    assert amlr_customer_id not in linked_ids
    db.rollback()

    seed_products(db, world.code, world.run_id)
    assert (
        set(db.scalars(select(DataProductBusinessTerm.business_term_id))) == linked_ids
    )
    assert db.get_one(BusinessTerm, amlr_customer_id).glossary_id == (
        result.authoritative_collection_id
    )


def test_reference_product_rerun_preserves_links_after_demo_accounts_are_disabled(
    world: World,
) -> None:
    # Account activity must not turn existing Product relationships into new contributions.
    from scripts.seed_demo_user_activity import seed as seed_activity

    db = world.db
    seed_products(db, world.code, world.run_id)
    seed_activity(db)
    assert (
        db.scalar(
            select(DataProductBusinessTerm.id)
            .join(
                BusinessTerm,
                BusinessTerm.id == DataProductBusinessTerm.business_term_id,
            )
            .join(User, User.id == BusinessTerm.business_term_owner_id)
            .where(User.is_disabled.is_(True))
            .limit(1)
        )
        is not None
    )
    before = snapshot(db)
    repeated = seed_products(db, world.code, world.run_id)
    assert repeated.business_term_links == 0
    assert snapshot(db) == before


def test_insufficient_assets_roll_back_all_products(world: World) -> None:
    with world.db.begin():
        world.db.execute(
            update(Asset)
            .where(Asset.metadata_json[REFERENCE_ASSET_KEY].as_string() == "1")
            .values(status="archived")
        )
    before = snapshot(world.db)
    with pytest.raises(RuntimeError, match="required 47, available 0"):
        seed_products(world.db, world.code, world.run_id)
    assert snapshot(world.db) == before


@pytest.mark.parametrize("domain_id", [None, -1])
def test_reference_seed_rejects_unassigned_or_foreign_outputs_atomically(
    world: World, domain_id: int | None
) -> None:
    # A large inventory cannot compensate for missing outputs in the Product's own domain.
    with world.db.begin():
        source = world.db.get_one(SourceSystem, world.source_id)
        source.data_domain_id = (
            domain_id
            if domain_id is None
            else world.db.scalars(
                select(Domain.id).where(Domain.id != source.data_domain_id)
            ).first()
        )
        apply_source_default_assignments(world.db, source)
    before = snapshot(world.db)
    with pytest.raises(RuntimeError, match="same-domain"):
        seed_products(world.db, world.code, world.run_id)
    assert snapshot(world.db) == before


def test_reference_seed_refuses_to_preserve_memberships_after_domain_change(
    world: World,
) -> None:
    # Reruns fail before making changes when a previously valid source loses its governance domain.
    seed_products(world.db, world.code, world.run_id)
    with world.db.begin():
        source = world.db.get_one(SourceSystem, world.source_id)
        source.data_domain_id = None
        apply_source_default_assignments(world.db, source)
    before = snapshot(world.db)
    with pytest.raises(RuntimeError, match="outside its Data Domain"):
        seed_products(world.db, world.code, world.run_id)
    assert snapshot(world.db) == before


def test_dedicated_reference_asset_seed_is_domain_scoped_and_repeatable(
    world: World,
) -> None:
    # Reference outputs retain exact catalog identities on the shared Unity platform.
    seed_policy_administrator(world.db)
    product_seeder.prepare_domain_assets(world.db)
    with world.db.begin():
        outputs = list(
            world.db.scalars(
                select(Asset).where(
                    Asset.name.like("reference_%"), Asset.asset_type.has(code="table")
                )
            )
        )
        assert len(outputs) == 47
        identities = {
            asset.id: (asset.source_system_id, asset.external_qualified_name)
            for asset in outputs
        }
        assert all(
            asset.source_system is not None and asset.effective_domain_id is not None
            for asset in outputs
        )
        assert all(
            (asset.metadata_json or {}).get(REFERENCE_ASSET_KEY) == "1"
            for asset in outputs
        )
    # The later main DAP seed must not change reference catalogue evidence or coverage.
    from scripts.seed_dap_technical_assets import DOMAIN_ASSETS
    from scripts.seed_dap_technical_assets import seed as seed_technical

    expected_table_count = sum(len(domain.tables) for domain in DOMAIN_ASSETS)
    technical_result = seed_technical(world.db)
    assert (
        sum(item.table_count for item in technical_result.summaries)
        == expected_table_count
    )

    product_seeder.prepare_domain_assets(world.db)
    # The domain Product plan retains its declared inventory independently of reference outputs.
    from scripts.seed_domain_data_products import seed as seed_domain_products

    domain_result = seed_domain_products(world.db)
    from scripts.reference_domain_data_products import PRODUCTS as DOMAIN_PRODUCTS

    assert domain_result.products_created == len(DOMAIN_PRODUCTS)
    assert domain_result.asset_links_created == expected_table_count
    with world.db.begin():
        repeated = {
            asset.id: (asset.source_system_id, asset.external_qualified_name)
            for asset in world.db.scalars(
                select(Asset).where(
                    Asset.name.like("reference_%"), Asset.asset_type.has(code="table")
                )
            )
        }
        assert repeated == identities


def test_non_table_inventory_cannot_fill_missing_table_allocations(
    world: World,
) -> None:
    # Enough technical Assets is not enough: every reserved Product output must be a table.
    with world.db.begin():
        tables = list(
            world.db.scalars(
                select(Asset)
                .where(
                    Asset.metadata_json[REFERENCE_ASSET_KEY].as_string() == "1",
                    Asset.asset_type.has(code="table"),
                )
                .order_by(Asset.id)
            )
        )
        column_type = world.db.scalars(
            select(AssetType).where(AssetType.code == "column")
        ).one()
        for table in tables[46:]:
            table.asset_type = column_type
    before = snapshot(world.db)
    with pytest.raises(RuntimeError, match="required 47, available 46"):
        seed_products(world.db, world.code, world.run_id)
    assert snapshot(world.db) == before


def test_changed_published_seed_definition_fails_without_overwriting(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Immutable versions cannot be silently refreshed by editing the seed plan."""
    seed_products(world.db, world.code, world.run_id)
    before = snapshot(world.db)
    monkeypatch.setattr(
        product_seeder,
        "PRODUCTS",
        (replace(PRODUCTS[0], description="Changed seed purpose"), *PRODUCTS[1:]),
    )
    with pytest.raises(RuntimeError, match="conflicts with immutable"):
        seed_products(world.db, world.code, world.run_id)
    assert snapshot(world.db) == before


@pytest.mark.parametrize("failure", ["disabled_owner", "missing_qualified_name"])
def test_invalid_publication_dependencies_leave_no_products(
    world: World, failure: str
) -> None:
    """Real application validation rejects incomplete seed dependencies atomically."""
    with world.db.begin():
        if failure == "disabled_owner":
            world.db.execute(update(User).values(is_disabled=True))
        else:
            world.db.execute(
                update(Asset)
                .where(Asset.metadata_json[REFERENCE_ASSET_KEY].as_string() == "1")
                .values(
                    external_qualified_name=None,
                    external_id=func.concat("seed:", Asset.id),
                )
            )
    before = snapshot(world.db)
    with pytest.raises((RuntimeError, HTTPException)):
        seed_products(world.db, world.code, world.run_id)
    assert snapshot(world.db) == before


def test_publication_rejection_rolls_back_all_product_compositions(
    world: World,
) -> None:
    # A rejected publication must not leave draft products or partially linked catalogue records.
    from app.data_products import service

    validate_publication = service.validate_publication

    def reject_publication(
        data: DataProductWrite,
        db: Session,
        actor: User,
        product: DataProduct | None = None,
    ) -> None:
        # Reject only the transition after Assets are linked, allowing initial draft creation.
        if data.status == "published":
            raise HTTPException(422, "Publication prerequisites changed")
        validate_publication(data, db, actor, product)

    before = snapshot(world.db)
    with (
        patch.object(
            service,
            "validate_publication",
            side_effect=reject_publication,
        ),
        pytest.raises(HTTPException, match="Publication prerequisites changed"),
    ):
        seed_products(world.db, world.code, world.run_id)
    assert snapshot(world.db) == before


def test_failure_during_last_product_rolls_back_every_product_and_term_revision(
    world: World,
) -> None:
    from app.data_products import service

    real_link = service.link_business_term
    calls = 0

    def fail_late(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == sum(len(p.terms) for p in PRODUCTS):
            raise RuntimeError("Injected late failure")
        return real_link(*args, **kwargs)

    before = snapshot(world.db)
    with (
        patch.object(service, "link_business_term", side_effect=fail_late),
        pytest.raises(RuntimeError, match="Injected late failure"),
    ):
        seed_products(world.db, world.code, world.run_id)
    assert snapshot(world.db) == before


def test_manual_product_and_assignments_are_excluded_and_preserved(
    world: World,
) -> None:
    db = world.db
    with db.begin():
        domain = db.scalars(select(Domain)).first()
        assert domain is not None
        product = DataProduct(
            name="Manual",
            definition="Manual content",
            type="subject-oriented",
            update_frequency="weekly",
            domain_id=domain.id,
            data_product_owner_id=domain.functional_owner_id,
            certification_status=False,
        )
        db.add(product)
        db.flush()
        asset_id = db.scalars(
            select(Asset.id)
            .where(Asset.source_system_id == world.source_id)
            .order_by(Asset.id)
        ).first()
        db.add(DataProductAsset(data_product_id=product.id, asset_id=asset_id))
    result = seed_products(db, world.code, world.run_id)
    assert asset_id not in {a.asset_id for a in result.allocations}
    assert product.definition == "Manual content"
    assert (
        db.scalars(
            select(DataProductAsset).where(DataProductAsset.asset_id == asset_id)
        )
        .one()
        .data_product_id
        == product.id
    )
    db.rollback()


def test_partial_composition_is_repaired_without_reshuffling(world: World) -> None:
    db = world.db
    initial = seed_products(db, world.code, world.run_id)
    with db.begin():
        link = db.scalars(
            select(DataProductAsset)
            .join(DataProduct, DataProduct.id == DataProductAsset.data_product_id)
            .where(DataProduct.status == "design")
            .order_by(DataProductAsset.id)
        ).first()
        assert link is not None
        removed_id = link.asset_id
        db.delete(link)
    result = seed_products(db, world.code, world.run_id)
    assert result.products == result.use_case_links == result.business_term_links == 0
    assert result.asset_links == 1
    assert {a.asset_id for a in result.allocations if a.reason == "preserved"} == {
        a.asset_id for a in initial.allocations if a.asset_id != removed_id
    }


@pytest.mark.parametrize(
    "failure", ["stale", "failed_scan", "too_many", "conflicting_owner", "foreign_term"]
)
def test_invalid_existing_state_is_reported_without_changes(
    world: World, failure: str
) -> None:
    db = world.db
    seed_products(db, world.code, world.run_id)
    with db.begin():
        if failure == "stale":
            db.execute(
                update(Asset)
                .where(Asset.metadata_json[REFERENCE_ASSET_KEY].as_string() == "1")
                .values(status="missing")
            )
        elif failure == "failed_scan":
            run = db.get(SourceSystemSyncRun, world.run_id)
            assert run is not None
            run.status = "failed"
        else:
            product = db.scalars(
                select(DataProduct)
                .where(DataProduct.status == "design")
                .order_by(DataProduct.id)
            ).first()
            assert product is not None
            if failure == "conflicting_owner":
                owner_id = db.scalars(
                    select(User.id).where(User.id != product.data_product_owner_id)
                ).first()
                assert owner_id is not None
                product.data_product_owner_id = owner_id
            elif failure == "foreign_term":
                # A seed rerun must not silently preserve an unrelated cross-domain Term proposal.
                term = db.scalar(
                    select(BusinessTerm)
                    .join(Glossary)
                    .where(Glossary.domain_id != product.domain_id)
                    .limit(1)
                )
                assert term is not None
                db.add(
                    DataProductBusinessTerm(
                        data_product_id=product.id,
                        business_term_id=term.id,
                        state="draft",
                        created_by_user_id=product.data_product_owner_id,
                        updated_by_user_id=product.data_product_owner_id,
                    )
                )
            else:
                asset_id = db.scalars(
                    select(Asset.id).where(
                        Asset.source_system_id == world.source_id,
                        Asset.id.not_in(select(DataProductAsset.asset_id)),
                        Asset.asset_type.has(code="table"),
                    )
                ).first()
                if asset_id is None:
                    asset_id = db.scalars(
                        select(Asset.id).where(
                            Asset.source_system_id == world.source_id,
                            Asset.id.not_in(select(DataProductAsset.asset_id)),
                        )
                    ).first()
                assert asset_id is not None
                db.add(DataProductAsset(data_product_id=product.id, asset_id=asset_id))
    before = snapshot(db)
    with pytest.raises(RuntimeError):
        seed_products(db, world.code, world.run_id)
    assert snapshot(db) == before


def test_product_use_case_api_permissions_idempotency_and_database_constraints(
    world: World,
) -> None:
    db = world.db
    seed_products(db, world.code, world.run_id)
    product = db.scalars(
        select(DataProduct)
        .where(DataProduct.status == "design")
        .order_by(DataProduct.id)
    ).first()
    assert product is not None
    owner = db.get(User, product.data_product_owner_id)
    assert owner is not None
    case = db.scalars(
        select(UseCase).where(
            UseCase.id.not_in(
                select(DataProductUseCase.use_case_id).where(
                    DataProductUseCase.data_product_id == product.id
                )
            )
        )
    ).first()
    assert case is not None
    case_id, product_id = case.id, product.id
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: owner
    try:
        client = TestClient(app)
        path = f"/data-products/{product_id}/use-cases"
        definition = next(item for item in PRODUCTS if item.name == product.name)
        assert len(client.get(path).json()) == len(definition.use_cases)
        assert client.post(path, json={"use_case_id": case_id}).status_code == 201
        assert client.post(path, json={"use_case_id": case_id}).status_code == 200
        assert client.post(path, json={"use_case_id": 2147483647}).status_code == 404
        assert client.post(path, json={"use_case_id": -1}).status_code == 422
        # A platform Guest can still govern this domain; use an account with no such authority.
        outsider = User(
            username=f"product-association-outsider-{uuid4().hex}",
            password="unused-test-hash",
            email="outsider@example.test",
            role="guest",
        )
        db.add(outsider)
        db.flush()
        app.dependency_overrides[get_current_user] = lambda: outsider
        assert client.get(path).status_code == 200
        assert client.post(path, json={"use_case_id": case_id}).status_code == 403
        assert client.delete(f"{path}/{case_id}").status_code == 403
        app.dependency_overrides[get_current_user] = lambda: owner
        assert client.delete(f"{path}/{case_id}").status_code == 204
        assert client.delete(f"{path}/{case_id}").status_code == 404
        with pytest.raises(IntegrityError), db.begin_nested():
            link = db.scalars(select(DataProductUseCase)).first()
            assert link is not None
            db.add(
                DataProductUseCase(
                    data_product_id=link.data_product_id, use_case_id=link.use_case_id
                )
            )
            db.flush()
        with pytest.raises(IntegrityError), db.begin_nested():
            db.add(
                DataProductUseCase(data_product_id=product_id, use_case_id=2147483647)
            )
            db.flush()
        link = db.scalars(
            select(DataProductUseCase).where(
                DataProductUseCase.data_product_id == product_id
            )
        ).first()
        assert link is not None
        link_id, linked_case_id = link.id, link.use_case_id
        linked_case = db.get(UseCase, linked_case_id)
        assert linked_case is not None
        db.delete(linked_case)
        db.flush()
        db.expire_all()
        assert db.get(DataProductUseCase, link_id) is None
        other_link_id = db.scalars(
            select(DataProductUseCase.id).where(
                DataProductUseCase.data_product_id == product_id
            )
        ).first()
        # An unpublished identity can still be deleted with its non-contract relationships.
        db.execute(
            delete(DataProductAsset).where(
                DataProductAsset.data_product_id == product_id
            )
        )
        db.delete(db.get(DataProduct, product_id))
        db.flush()
        db.expire_all()
        assert db.get(DataProductUseCase, other_link_id) is None
        db.rollback()
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


def test_existing_manual_draft_and_retired_link_are_never_republished(
    world: World,
) -> None:
    from app.business_terms import service as term_service
    from app.business_terms.models.revision import BusinessTermRevision
    from app.business_terms.schemas import WorkingRevisionWrite

    db = world.db
    seed_products(db, world.code, world.run_id)
    # Use the seeded Product link to distinguish this Business Term from other glossary namesakes.
    product = PRODUCTS[0]
    term, link = db.execute(
        select(BusinessTerm, DataProductBusinessTerm)
        .join(
            DataProductBusinessTerm,
            DataProductBusinessTerm.business_term_id == BusinessTerm.id,
        )
        .join(DataProduct, DataProduct.id == DataProductBusinessTerm.data_product_id)
        .where(BusinessTerm.name == product.terms[0], DataProduct.name == product.name)
    ).one()
    actor = db.get(User, term.business_term_owner_id)
    assert actor is not None
    published_id = term.published_revision_id
    term_service.save_working_revision(
        db,
        term.id,
        WorkingRevisionWrite(
            name=term.name, definition="Manually authored working draft", properties=[]
        ),
        actor,
        term.row_version,
    )
    working_id = term.working_revision_id
    link.state = "retired"
    db.commit()
    before = snapshot(db)
    result = seed_products(db, world.code, world.run_id)
    assert result.business_term_links == 0
    assert snapshot(db) == before
    revision = db.get(BusinessTermRevision, working_id)
    saved_term = db.get(BusinessTerm, term.id)
    assert revision is not None
    assert saved_term is not None
    assert revision.definition == "Manually authored working draft"
    assert saved_term.published_revision_id == published_id
    db.rollback()
