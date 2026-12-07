"""Source-only demo classification checks: these tests never open a database session."""

from collections import Counter

import pytest

from app.tags.entity_types import TagEntityType
from app.tags.schemas import TagCreate
from scripts import reference_tags as definitions
from scripts.reference_catalog import CATALOG
from scripts.reference_cdes import designations
from scripts.reference_data_products import PRODUCTS
from scripts.reference_use_cases import USE_CASES
from scripts.seed_unity_catalog_demo import SCHEMAS


def test_global_vocabulary_uses_existing_validation_and_unique_identities() -> None:
    # Global definitions are valid reusable labels, not one copy per domain.
    definitions.validate_definitions()
    assert len(definitions.TAGS) == 18
    for tag in definitions.TAGS:
        parsed = TagCreate(
            name=tag.name, slug=tag.slug, description=tag.description, color=tag.color
        )
        assert parsed.color and parsed.description and parsed.slug == tag.slug
        # Pastel seed colors retain WCAG AA text contrast with the pill's dark foreground.
        rgb = [int(tag.color[index : index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [
            value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
            for value in rgb
        ]
        luminance = sum(
            value * weight
            for value, weight in zip(linear, (0.2126, 0.7152, 0.0722), strict=True)
        )
        assert (luminance + 0.05) / 0.05 >= 4.5
    assert (
        len({t.name.casefold() for t in definitions.TAGS})
        == len({t.slug for t in definitions.TAGS})
        == 18
    )


def test_uneven_distribution_leaves_meaningful_untagged_catalogue() -> None:
    # Percentages are calculated from checked-in catalogue definitions, never database inventory.
    plan = definitions.assignments()
    counts = Counter(item.entity_type.value for item in plan)
    totals = dict(
        critical_data_element=len(designations()),
        data_product=len(PRODUCTS),
        use_case=sum(map(len, USE_CASES.values())),
        glossary=sum(map(len, CATALOG.values())),
        business_term=sum(len(g.terms) for gs in CATALOG.values() for g in gs),
        data_asset=1
        + len(SCHEMAS)
        + sum(1 + len(t.columns) for s in SCHEMAS for t in s.tables),
    )
    assert counts == dict(
        data_product=9,
        use_case=20,
        glossary=10,
        business_term=90,
        data_asset=114,
        critical_data_element=20,
    )
    assert totals == dict(
        data_product=15,
        use_case=72,
        glossary=41,
        business_term=360,
        data_asset=353,
        critical_data_element=80,
    )
    assert sum(len(item.tags) for item in plan) == 413
    assert sum(len(item.tags) <= 3 for item in plan) >= len(plan) * 0.95
    assert max(len(item.tags) for item in plan) == 5
    assert all(0 < counts[kind] < total for kind, total in totals.items())


def test_semantic_mappings_are_stable_and_cross_entity() -> None:
    # Consent discovery joins related technical, product, scenario and business vocabulary records.
    plan = definitions.assignments()
    assert plan == definitions.assignments()
    assert len({(p.entity_type, p.scope, p.name) for p in plan}) == len(plan)
    gdpr = {p.entity_type for p in plan if "gdpr" in p.tags}
    assert gdpr == set(TagEntityType)
    assert definitions.CASE_TAGS["Claims Fraud Detection"] == (
        "risk-management",
        "machine-learning",
        "ai-ready",
    )
    consent = next(
        p
        for p in plan
        if p.entity_type == TagEntityType.BUSINESS_TERM and p.name == "Customer Consent"
    )
    assert consent.tags == ("personal-data", "gdpr")
    used = {slug for p in plan for slug in p.tags}
    assert {t.slug for t in definitions.TAGS} - used == {
        "real-time",
        "legacy",
        "under-review",
    }
    frequencies = Counter(slug for p in plan for slug in p.tags)
    assert frequencies["customer-analytics"] > 50 > frequencies["machine-learning"]


@pytest.mark.parametrize(
    "mapping,key",
    [
        ("PRODUCT_TAGS", "customer.missing_product"),
        ("CASE_TAGS", "Missing scenario"),
        ("GLOSSARY_TAGS", "Missing vocabulary"),
    ],
)
def test_stale_declarative_references_fail_clearly(
    monkeypatch, mapping: str, key: str
) -> None:
    # A mistyped mapping is a broken dependency, not permission to silently omit demonstration data.
    changed = dict(getattr(definitions, mapping))
    changed[key] = ("gdpr",)
    monkeypatch.setattr(definitions, mapping, changed)
    with pytest.raises(ValueError, match="Invalid demo Tag mapping: unknown seeded"):
        definitions.validate_definitions()
