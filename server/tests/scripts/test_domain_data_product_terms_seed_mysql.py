"""Verify domain-safe Business Term coverage on isolated PostgreSQL."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.core.database import model_registry  # noqa: F401
from tests.scripts.seed_support import seed_policy_administrator

# isort: split
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.data_products.model import DataProduct, DataProductBusinessTerm
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.users.model import User
from scripts.reference_domain_data_product_terms import (
    DOMAIN_MATURITY,
    PRODUCT_TERMS,
)
from scripts.reference_domain_data_products import PRODUCTS as DOMAIN_PRODUCTS
from scripts.seed_application_domains_and_daps import seed as seed_daps
from scripts.seed_dap_technical_assets import seed as seed_technical_assets
from scripts.seed_domain_data_product_terms import (
    _cross_domain_violations,
)
from scripts.seed_domain_data_product_terms import (
    seed as seed_product_terms,
)
from scripts.seed_domain_data_products import seed as seed_domain_products
from scripts.seed_reference_data import seed as seed_reference_data

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


@pytest.fixture
def db(mysql_catalogue) -> Generator[Session, None, None]:
    """Keep all demo prerequisites, associations and revision updates rollback-only."""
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


def _seed_prerequisites(db: Session) -> None:
    """Create the same reference glossary and DAP catalogue expected by the seed."""
    seed_reference_data(db)
    seed_policy_administrator(db)
    seed_daps(db)
    seed_technical_assets(db)
    seed_domain_products(db)


def test_seed_publishes_domain_terms_with_maturity_variation_and_stable_reruns(
    db: Session,
) -> None:
    """Publish only declared links, preserve manual metadata and expose both tiers."""
    _seed_prerequisites(db)
    with db.begin():
        customer_profile = db.scalars(
            select(DataProduct).where(DataProduct.name == "Customer 360 Profile")
        ).one()
        # The manual link belongs to Customer's authoritative glossary, where Party originates.
        party = db.scalars(
            select(BusinessTerm)
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .where(
                BusinessTerm.name == "Party",
                Glossary.name == "Customer & Party",
                Glossary.domain_id == customer_profile.domain_id,
            )
        ).one()
        assert party.published_revision_id is not None
        manual_link = DataProductBusinessTerm(
            data_product_id=customer_profile.id,
            business_term_id=party.id,
            state="published",
            pending_retirement=False,
            introduced_revision_id=party.published_revision_id,
            created_by_user_id=customer_profile.data_product_owner_id,
            updated_by_user_id=customer_profile.data_product_owner_id,
            row_version=1,
        )
        db.add(manual_link)
        db.flush()
        manual_link_snapshot = (
            manual_link.id,
            manual_link.state,
            manual_link.introduced_revision_id,
            manual_link.row_version,
        )

    result = seed_product_terms(db)
    assert result.products_resolved == len(DOMAIN_PRODUCTS)
    assert result.relationships_created == sum(
        len(item.terms) for item in PRODUCT_TERMS
    )
    assert result.invalid_cross_domain_associations == 0
    assert result.products_with_terms + result.products_without_terms == len(
        DOMAIN_PRODUCTS
    )
    assert result.products_without_terms == 2
    assert result.total_published_relationships == sum(
        item.linked_term_count for item in result.summaries
    )
    assert (
        result.total_published_relationships
        == sum(len(item.terms) for item in PRODUCT_TERMS) + 1
    )
    assert len(result.summaries) == len(DOMAIN_PRODUCTS)

    summaries_by_product = {item.data_product: item for item in result.summaries}
    product_by_key = {item.key: item for item in DOMAIN_PRODUCTS}
    assignments = {item.product_key: set(item.terms) for item in PRODUCT_TERMS}
    for assignment in PRODUCT_TERMS:
        definition = product_by_key[assignment.product_key]
        summary = summaries_by_product[definition.name]
        assert summary.maturity_tier == DOMAIN_MATURITY[definition.domain_key]
        if definition.name == "Customer 360 Profile":
            assert {term.name for term in summary.linked_terms} == (
                assignments[assignment.product_key] | {"Party"}
            )
        else:
            assert {term.name for term in summary.linked_terms} == assignments[
                assignment.product_key
            ]
        assert all(term.glossary for term in summary.linked_terms)

    averages = dict(result.average_links_by_tier)
    assert averages["high"] > averages["low"]
    assert summaries_by_product["Financial Performance & Planning"].linked_term_count
    assert summaries_by_product["General Ledger & Reconciliation"].linked_term_count
    assert summaries_by_product["Banking Accounts & Products"].linked_term_count
    assert summaries_by_product["Mortgage, Lending & Payments"].linked_term_count
    assert (
        summaries_by_product["Technology Service Operations"].coverage_status
        == "unlinked"
    )
    assert (
        summaries_by_product["Enterprise Reference Data"].coverage_status == "unlinked"
    )

    products = list(
        db.scalars(
            select(DataProduct).where(
                DataProduct.name.in_([item.name for item in DOMAIN_PRODUCTS])
            )
        )
    )
    assert _cross_domain_violations(db, products) == ()
    link_count_before = db.scalar(
        select(func.count()).select_from(DataProductBusinessTerm)
    )
    existing_pairs = [
        (link.data_product_id, link.business_term_id)
        for link in db.scalars(select(DataProductBusinessTerm))
    ]
    assert len(existing_pairs) == len(set(existing_pairs))
    revision_count_before = db.scalar(
        select(func.count()).select_from(BusinessTermRevision)
    )
    link_snapshot_before = {
        (link.data_product_id, link.business_term_id): (
            link.id,
            link.state,
            link.introduced_revision_id,
            link.row_version,
        )
        for link in db.scalars(select(DataProductBusinessTerm))
    }

    db.rollback()
    repeated = seed_product_terms(db)
    assert repeated.relationships_created == 0
    assert db.scalar(select(func.count()).select_from(DataProductBusinessTerm)) == (
        link_count_before
    )
    assert db.scalar(select(func.count()).select_from(BusinessTermRevision)) == (
        revision_count_before
    )
    link_snapshot_after = {
        (link.data_product_id, link.business_term_id): (
            link.id,
            link.state,
            link.introduced_revision_id,
            link.row_version,
        )
        for link in db.scalars(select(DataProductBusinessTerm))
    }
    assert link_snapshot_after == link_snapshot_before
    assert manual_link_snapshot in {
        (
            link.id,
            link.state,
            link.introduced_revision_id,
            link.row_version,
        )
        for link in db.scalars(select(DataProductBusinessTerm))
    }

    previous_overrides = app.dependency_overrides.copy()

    def override_db() -> Generator[Session, None, None]:
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        product = db.scalars(
            select(DataProduct).where(
                DataProduct.name == "Financial Performance & Planning"
            )
        ).one()
        # Catalogue readback requires a signed-in person even when the seed runs without HTTP.
        app.dependency_overrides[get_current_user] = lambda: db.get_one(
            User, product.data_product_owner_id
        )
        response = TestClient(app).get(f"/data-products/{product.id}/business-terms")
        assert response.status_code == 200, response.text
        assert {item["business_term_name"] for item in response.json()} == assignments[
            "finance.performance"
        ]
        low_product = db.scalars(
            select(DataProduct).where(DataProduct.name == "Enterprise Reference Data")
        ).one()
        low_response = TestClient(app).get(
            f"/data-products/{low_product.id}/business-terms"
        )
        assert low_response.status_code == 200, low_response.text
        assert low_response.json() == []
        term_id = db.scalars(
            select(BusinessTerm.id)
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .join(Domain, Domain.id == Glossary.domain_id)
            .where(
                Domain.name == "Finance", BusinessTerm.name == "Financial Transaction"
            )
        ).one()
        term_response = TestClient(app).get(f"/business-terms/{term_id}")
        assert term_response.status_code == 200, term_response.text
        assert term_response.json()["name"] == "Financial Transaction"
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)
