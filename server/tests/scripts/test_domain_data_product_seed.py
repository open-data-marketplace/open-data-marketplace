"""Verify the domain Data Product plan without database access."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.data_products.model import DataProduct
from scripts import seed_domain_data_products as seed_module
from scripts.reference_catalog import COUNTRIES
from scripts.reference_domain_data_products import (
    PRODUCTS,
    PUBLISHED_PRODUCT_KEYS,
    SEED_MARKER,
)
from scripts.seed_dap_technical_assets import DOMAIN_ASSETS


def test_definitions_create_two_disjoint_products_for_every_domain() -> None:
    """Keep the plan at twenty products and partition each DAP's declared tables."""
    seed_module._validate_definitions()
    assert len(PRODUCTS) == 20 + 3 * len(COUNTRIES)
    # Seventeen domain publications complement the six reference publications.
    assert len(PUBLISHED_PRODUCT_KEYS) == 17 + len(COUNTRIES)
    assert PUBLISHED_PRODUCT_KEYS <= {item.key for item in PRODUCTS}
    expected_domains = {definition.domain_key for definition in DOMAIN_ASSETS}
    assert {definition.domain_key for definition in PRODUCTS} == expected_domains
    for domain_key in expected_domains:
        products = [item for item in PRODUCTS if item.domain_key == domain_key]
        assert len(products) == (3 if domain_key in {c.key for c in COUNTRIES} else 2)
        tables = [table for product in products for table in product.technical_tables]
        assert len(tables) == len(set(tables))
        assert all(3 <= len(item.technical_tables) <= 11 for item in products)


def test_definition_validation_rejects_repeated_table_assignments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A table cannot be promised to two products in the same DAP."""
    customer_profile, customer_consent, *others = PRODUCTS
    monkeypatch.setattr(
        seed_module,
        "PRODUCTS",
        (
            customer_profile,
            customer_consent.__class__(
                key=customer_consent.key,
                name=customer_consent.name,
                description=customer_consent.description,
                technical_tables=(
                    customer_consent.technical_tables[0],
                    customer_profile.technical_tables[0],
                    *customer_consent.technical_tables[2:],
                ),
                update_frequency=customer_consent.update_frequency,
            ),
            *others,
        ),
    )
    with pytest.raises(RuntimeError, match="partition its declared technical tables"):
        seed_module._validate_definitions()


def test_cross_domain_validator_reports_actual_dap_domain_with_record_details() -> None:
    """A finance product linked through a Customer DAP fails with actionable detail."""
    product = DataProduct(
        id=12,
        name="Financial Performance & Planning",
        definition=SEED_MARKER,
        type="subject-oriented",
        update_frequency="daily",
        data_product_owner_id=21,
        domain_id=3,
        certification_status=False,
    )
    association = SimpleNamespace(data_product_id=12)
    asset = SimpleNamespace(
        id=88,
        name="customer_profile",
        effective_domain_id=1,
        asset_type=SimpleNamespace(code="table"),
        origin="discovered",
        status="active",
        metadata_json={
            seed_module.TECHNICAL_SEED_METADATA_KEY: (
                seed_module.TECHNICAL_SEED_VERSION
            )
        },
    )
    source = SimpleNamespace(code="dap_customer", data_domain_id=1, is_active=True)
    db = Mock()
    db.execute.return_value = [(association, asset, source)]
    db.scalars.side_effect = [
        [SimpleNamespace(id=3, name="Finance")],
        [SimpleNamespace(id=1, name="Customer")],
    ]

    violations = seed_module._cross_domain_violations(db, [product])

    assert len(violations) == 1
    assert "Financial Performance" in violations[0]
    assert "customer_profile" in violations[0]
    assert "dap_customer" in violations[0]
    assert "Finance" in violations[0]
    assert "Customer" in violations[0]


def test_cross_domain_validator_accepts_marked_table_from_the_matching_dap() -> None:
    """A same-domain marked table is a valid technical product membership."""
    product = DataProduct(
        id=12,
        name="Financial Performance & Planning",
        definition=SEED_MARKER,
        type="subject-oriented",
        update_frequency="daily",
        data_product_owner_id=21,
        domain_id=3,
        certification_status=False,
    )
    association = SimpleNamespace(data_product_id=12)
    asset = SimpleNamespace(
        id=88,
        name="trial_balance",
        effective_domain_id=3,
        asset_type=SimpleNamespace(code="table"),
        origin="discovered",
        status="active",
        metadata_json={
            seed_module.TECHNICAL_SEED_METADATA_KEY: (
                seed_module.TECHNICAL_SEED_VERSION
            )
        },
    )
    source = SimpleNamespace(
        code="unity_catalog_domain_demo", data_domain_id=3, is_active=True
    )
    db = Mock()
    db.execute.return_value = [(association, asset, source)]
    db.scalars.side_effect = [[SimpleNamespace(id=3, name="Finance")], []]

    assert seed_module._cross_domain_violations(db, [product]) == ()
