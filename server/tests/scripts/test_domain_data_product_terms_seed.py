from scripts.reference_domain_data_product_terms import (
    DOMAIN_MATURITY,
    PRODUCT_TERMS,
)
from scripts.reference_domain_data_products import PRODUCTS
from scripts.seed_domain_data_product_terms import (
    _coverage_status,
    _validate_definitions,
)


def test_product_term_plan_reuses_unique_same_domain_reference_terms() -> None:
    """Keep every declared link inside the existing canonical glossary inventory."""
    _validate_definitions()


def test_maturity_plan_covers_required_rich_sparse_and_unlinked_scenarios() -> None:
    """Ensure the required Finance/Banking coverage and low-tier gaps stay explicit."""
    product_by_key = {product.key: product for product in PRODUCTS}
    assignments = {item.product_key: item.terms for item in PRODUCT_TERMS}

    assert DOMAIN_MATURITY["finance"] == "high"
    assert DOMAIN_MATURITY["bank"] == "high"
    for domain_key in ("finance", "bank"):
        domain_products = [
            product for product in PRODUCTS if product.domain_key == domain_key
        ]
        assert all(assignments[product.key] for product in domain_products)
        assert (
            assignments[domain_products[0].key] != assignments[domain_products[1].key]
        )

    low_counts = [
        len(assignments[key])
        for key in assignments
        if DOMAIN_MATURITY[product_by_key[key].domain_key] == "low"
    ]
    assert any(count == 0 for count in low_counts)
    assert any(1 <= count <= 2 for count in low_counts)


def test_coverage_status_reflects_published_term_counts() -> None:
    """Keep report labels aligned with effective published relationship counts."""
    assert _coverage_status(0) == "unlinked"
    assert _coverage_status(1) == "sparse"
    assert _coverage_status(2) == "sparse"
    assert _coverage_status(3) == "moderate"
    assert _coverage_status(4) == "covered"
