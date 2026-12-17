"""Verify domain-safe Data Product compositions on isolated PostgreSQL."""

from collections import Counter
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401
from tests.scripts.seed_support import seed_policy_administrator

# isort: split
from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductRelease,
)
from app.data_products.review_model import DataProductReview
from app.domains.model import Domain
from app.main import app
from app.source_systems.model import SourceSystem
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.reference_domain_data_products import PRODUCTS, SEED_MARKER
from scripts.seed_application_domains_and_daps import seed as seed_daps
from scripts.seed_dap_technical_assets import (
    SEED_METADATA_KEY as TECHNICAL_SEED_METADATA_KEY,
)
from scripts.seed_dap_technical_assets import (
    SEED_VERSION as TECHNICAL_SEED_VERSION,
)
from scripts.seed_dap_technical_assets import (
    seed as seed_technical_assets,
)
from scripts.seed_domain_data_products import (
    _cross_domain_violations,
)
from scripts.seed_domain_data_products import (
    seed as seed_domain_products,
)
from scripts.seed_reference_data import DOMAINS
from scripts.seed_reference_data import seed as seed_reference_data

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


@pytest.fixture
def db(mysql_catalogue) -> Generator[Session, None, None]:
    """Keep every prerequisite and product change inside a rollback transaction."""
    isolated, _config = mysql_catalogue
    with (
        isolated.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
            autoflush=False,
        ) as session,
    ):
        try:
            yield session
        finally:
            transaction.rollback()


def test_domain_seed_preserves_same_family_sibling_outputs(db):
    _seed_prerequisites(db)
    seed_domain_products(db)
    with db.begin():
        product = db.scalar(
            select(DataProduct)
            .where(DataProduct.definition.contains(SEED_MARKER))
            .order_by(DataProduct.id)
        )
        asset_id = db.scalar(
            select(DataProductAsset.asset_id).where(
                DataProductAsset.data_product_id == product.id
            )
        )
        sibling = DataProduct(
            name="Shared family output fixture",
            definition="Separate major fixture",
            type=product.type,
            update_frequency=product.update_frequency,
            domain_id=product.domain_id,
            data_product_owner_id=product.data_product_owner_id,
            family_id=product.family_id,
            major_version=2,
            predecessor_id=product.id,
            certification_status=False,
        )
        db.add(sibling)
        db.flush()
        db.add(DataProductAsset(data_product_id=sibling.id, asset_id=asset_id))
        db.flush()
        sibling_id = sibling.id
    result = seed_domain_products(db)
    assert result.products_created == 0
    assert set(
        db.scalars(
            select(DataProductAsset.data_product_id).where(
                DataProductAsset.asset_id == asset_id
            )
        )
    ) == {product.id, sibling_id}


def _seed_prerequisites(db: Session) -> None:
    """Build the same canonical domain, DAP and technical hierarchy used in demos."""
    seed_reference_data(db)
    seed_policy_administrator(db)
    seed_daps(db)
    seed_technical_assets(db)


def test_seed_creates_twenty_domain_owned_products_with_distinct_dap_tables(
    db: Session,
) -> None:
    """Persist 2 products per domain, each linked only to its own DAP tables."""
    _seed_prerequisites(db)
    with db.begin():
        manual_domain = db.scalars(
            select(Domain).where(Domain.name == "Customer")
        ).one()
        table_type = db.scalars(
            select(AssetType).where(AssetType.code == "table")
        ).one()
        manual_asset = Asset(
            name="user-maintained-table",
            asset_type_id=table_type.id,
            description="Not managed by the domain product seed.",
        )
        manual_product = DataProduct(
            name="User-maintained Data Product",
            definition="Manual description.",
            type="subject-oriented",
            update_frequency="weekly",
            data_product_owner_id=manual_domain.functional_owner_id,
            domain_id=manual_domain.id,
            certification_status=False,
        )
        db.add_all([manual_asset, manual_product])
        db.flush()
        manual_link = DataProductAsset(
            data_product_id=manual_product.id,
            asset_id=manual_asset.id,
        )
        db.add(manual_link)
        db.flush()
        manual_snapshot = (
            manual_product.name,
            manual_product.definition,
            manual_product.domain_id,
            manual_product.data_product_owner_id,
            manual_link.id,
            manual_link.asset_id,
        )

    result = seed_domain_products(db)

    assert result.products_created == len(PRODUCTS)
    assert result.asset_links_created == 185
    assert result.cross_domain_violations == 0
    assert len(result.summaries) == len(PRODUCTS)
    assert Counter(summary.domain for summary in result.summaries) == {
        domain.name: 3 if domain.parent_key else 2 for domain in DOMAINS
    }

    seeded_products = list(
        db.scalars(
            select(DataProduct).where(DataProduct.definition.contains(SEED_MARKER))
        )
    )
    assert len(seeded_products) == len(PRODUCTS)
    # Published examples must have real immutable releases; Build examples have none.
    assert Counter(product.status for product in seeded_products) == {
        "published": 25,
        "build": 11,
        "design": 8,
    }
    seeded_product_ids = [product.id for product in seeded_products]
    # The complete demo loads its curated Products without filling the live advisory queue.
    assert (
        db.scalar(
            select(DataProductReview.id)
            .where(DataProductReview.data_product_id.in_(seeded_product_ids))
            .limit(1)
        )
        is None
    )
    releases = list(
        db.scalars(
            select(DataProductRelease).where(
                DataProductRelease.data_product_id.in_(seeded_product_ids)
            )
        )
    )
    assert len(releases) == 25
    release_snapshot = {
        (
            release.id,
            release.data_product_id,
            release.version,
            release.declaration_sha256,
        )
        for release in releases
    }
    for product in seeded_products:
        product_releases = [r for r in releases if r.data_product_id == product.id]
        if product.status == "published":
            assert len(product_releases) == 1
            assert product.current_published_version == product_releases[0].version
        else:
            assert not product_releases
            assert product.current_published_version is None
    assert (
        db.scalar(
            select(DataProductBusinessTerm.id)
            .where(DataProductBusinessTerm.data_product_id.in_(seeded_product_ids))
            .limit(1)
        )
        is None
    )
    products_by_name = {product.name: product for product in seeded_products}
    memberships = {
        (assignment.domain_id, assignment.user_id)
        for assignment in db.scalars(select(UserDomainResponsibility))
    }
    product_assets: dict[str, set[str]] = {}
    all_linked_assets: list[Asset] = []
    for product in seeded_products:
        domain = db.get(Domain, product.domain_id)
        owner = db.get(User, product.data_product_owner_id)
        assert domain is not None
        assert owner is not None and not owner.is_disabled
        assert (domain.id, owner.id) in memberships
        assert product.created_at and product.updated_at
        links = list(
            db.scalars(
                select(DataProductAsset)
                .where(DataProductAsset.data_product_id == product.id)
                .order_by(DataProductAsset.asset_id)
            )
        )
        assert 3 <= len(links) <= 11
        linked_assets = []
        for link in links:
            asset = db.get(Asset, link.asset_id)
            assert asset is not None
            linked_assets.append(asset)
        all_linked_assets.extend(linked_assets)
        assert all(asset.asset_type.code == "table" for asset in linked_assets)
        assert all(asset.source_system_id is not None for asset in linked_assets)
        sources = {
            db.get(SourceSystem, asset.source_system_id) for asset in linked_assets
        }
        assert len(sources) == 1
        source = next(iter(sources))
        assert source is not None
        assert source.data_domain_id is None
        assert all(asset.effective_domain_id == domain.id for asset in linked_assets)
        assert all(
            (asset.metadata_json or {}).get(TECHNICAL_SEED_METADATA_KEY)
            == TECHNICAL_SEED_VERSION
            for asset in linked_assets
        )
        product_assets[product.name] = {asset.name for asset in linked_assets}
    assert (
        len(
            {
                asset_id
                for product in seeded_products
                for asset_id in db.scalars(
                    select(DataProductAsset.asset_id).where(
                        DataProductAsset.data_product_id == product.id
                    )
                )
            }
        )
        == 185
    )
    for definition in PRODUCTS:
        product = products_by_name[definition.name]
        assert product_assets[product.name] == set(definition.technical_tables)
    for domain_definition in DOMAINS:
        domain_products = [
            item for item in PRODUCTS if item.domain_key == domain_definition.key
        ]
        assert product_assets[domain_products[0].name].isdisjoint(
            product_assets[domain_products[1].name]
        )

    def parents(child_ids: set[int]) -> dict[int, int]:
        # Check containment only for linked tables and their immediate ancestor levels.
        rows = db.execute(
            select(AssetRelationship.target_asset_id, AssetRelationship.source_asset_id)
            .join(AssetRelationshipType)
            .where(
                AssetRelationshipType.code == "contains",
                AssetRelationship.target_asset_id.in_(child_ids),
            )
        )
        return {child_id: parent_id for child_id, parent_id in rows}

    schema_by_table = parents({asset.id for asset in all_linked_assets})
    catalog_by_schema = parents(set(schema_by_table.values()))
    ancestor_ids = set(schema_by_table.values()) | set(catalog_by_schema.values())
    ancestors = {
        asset.id: asset
        for asset in db.scalars(select(Asset).where(Asset.id.in_(ancestor_ids)))
    }
    for table in all_linked_assets:
        schema = ancestors[schema_by_table[table.id]]
        catalog = ancestors[catalog_by_schema[schema.id]]
        assert schema.asset_type.code == "schema"
        assert catalog.asset_type.code == "catalog"
        assert (
            table.source_system_id
            == schema.source_system_id
            == catalog.source_system_id
        )

    violation_rows = _cross_domain_violations(db, seeded_products)
    assert violation_rows == ()

    db.rollback()
    repeated = seed_domain_products(db)
    assert repeated.products_created == repeated.asset_links_created == 0
    assert repeated.cross_domain_violations == 0
    assert len(repeated.summaries) == len(PRODUCTS)
    # Reruns reuse releases instead of creating another version of each example.
    assert {
        (
            release.id,
            release.data_product_id,
            release.version,
            release.declaration_sha256,
        )
        for release in db.scalars(
            select(DataProductRelease).where(
                DataProductRelease.data_product_id.in_(seeded_product_ids)
            )
        )
    } == release_snapshot
    db.refresh(manual_product)
    db.refresh(manual_link)
    assert (
        manual_product.name,
        manual_product.definition,
        manual_product.domain_id,
        manual_product.data_product_owner_id,
        manual_link.id,
        manual_link.asset_id,
    ) == manual_snapshot

    customer_product = products_by_name["Customer 360 Profile"]
    customer_owner = db.get(User, customer_product.data_product_owner_id)
    assert customer_owner is not None
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: customer_owner
    try:
        with TestClient(app) as client:
            discovery = client.get(
                "/data-products/discovery",
                params={
                    "search": customer_product.name,
                    "domain_ids": [customer_product.domain_id],
                },
            )
            detail = client.get(f"/data-products/{customer_product.id}")
            asset_page = client.get(f"/data-products/{customer_product.id}/assets")
        assert discovery.status_code == 200
        assert any(
            item["id"] == customer_product.id for item in discovery.json()["items"]
        )
        assert detail.status_code == 200
        assert detail.json()["data_product_owner_id"] == customer_owner.id
        assert asset_page.status_code == 200
        assert len(asset_page.json()["items"]) == 5
    finally:
        app.dependency_overrides.clear()


def test_cross_domain_validation_detects_wrong_dap_domain(db: Session) -> None:
    """An Asset's Data Domain change is reported for every affected Product link."""
    _seed_prerequisites(db)
    seed_domain_products(db)
    finance_domain = db.scalars(select(Domain).where(Domain.name == "Finance")).one()
    customer_domain = db.scalars(select(Domain).where(Domain.name == "Customer")).one()
    # Reassign the linked tables and leave unrelated Finance Assets outside this scenario.
    asset_ids = list(
        db.scalars(
            select(DataProductAsset.asset_id)
            .join(DataProduct)
            .where(DataProduct.domain_id == finance_domain.id)
        )
    )
    assert asset_ids
    for asset in db.scalars(select(Asset).where(Asset.id.in_(asset_ids))):
        asset.data_domain_id = customer_domain.id
    db.flush()
    seeded_products = list(
        db.scalars(
            select(DataProduct).where(DataProduct.domain_id == finance_domain.id)
        )
    )

    violations = _cross_domain_violations(db, seeded_products)

    assert len(violations) == len(asset_ids)
    assert all("Finance" in violation for violation in violations)
    assert all("Customer" in violation for violation in violations)
