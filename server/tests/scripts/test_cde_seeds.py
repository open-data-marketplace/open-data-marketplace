"""The CDE plan is derived exclusively from declared reference vocabulary."""

from collections import Counter
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from scripts import seed_critical_data_elements as seed
from scripts.reference_catalog import CATALOG, COUNTRIES
from scripts.reference_cdes import REFERENCE_DATE, designations, validate_definitions


def test_meaningful_source_plan_and_balanced_distributions():
    # Enterprise examples reuse existing concepts; no Term or user is created merely to meet volume targets.
    validate_definitions()
    plan = designations()
    baseline = plan[:48]
    assert (
        len(plan) == 48 + 4 * len(COUNTRIES)
        and sum(item.enterprise for item in plan) == 8
    )
    assert Counter(
        item.domain for item in plan if not item.enterprise
    ) == dict.fromkeys(CATALOG, 4)
    assert Counter(item.criticality.value for item in baseline) == {
        "CRITICAL": 12,
        "HIGH": 24,
        "MEDIUM": 12,
    }
    assert Counter(item.status.value for item in baseline) == {
        "APPROVED": 34,
        "PROPOSED": 10,
        "RETIRED": 4,
    }
    assert len({(item.domain, item.term) for item in plan}) == len(plan) - 2
    assert sum(len(g.terms) for groups in CATALOG.values() for g in groups) == 20 * len(
        CATALOG
    )
    assert (
        len({item.justification for item in plan})
        == len({item.business_impact for item in plan})
        == len(plan)
    )
    for item in plan:
        assert (
            item.glossary
            and len(item.justification) > 60
            and len(item.business_impact) > 60
        )
        assert 1 <= item.steward <= 5
        assert item.created_at.date() < REFERENCE_DATE
    assert sum(item.review_date is None for item in baseline) == 6
    assert (
        sum(
            item.review_date is not None and item.review_date < REFERENCE_DATE
            for item in baseline
        )
        == 6
    )
    assert designations() == plan


def test_country_designations_preserve_original_enterprise_history() -> None:
    # New domain designations follow, rather than displace, existing immutable enterprise schedules.
    plan = designations()
    assert all(item.enterprise for item in plan[40:48])
    assert [item.ordinal for item in plan[:48]] == list(range(48))
    for country in COUNTRIES:
        rows = [item for item in plan if item.domain == country.key]
        assert len(rows) == 4
        assert tuple(item.term for item in rows) == country.anchors[:4]
        assert not any(item.enterprise for item in rows)
        assert [item.status.value for item in rows] == ["APPROVED"] * 3 + ["PROPOSED"]


@pytest.mark.parametrize(
    "arguments, message",
    [([], "Re-run with --confirm"), (["--confirm"], "does not match")],
)
def test_cli_requires_explicit_database_confirmation(monkeypatch, arguments, message):
    # A missing acknowledgement cannot open a database session or accidentally seed an application database.
    monkeypatch.setattr(
        seed, "engine", SimpleNamespace(url=SimpleNamespace(database="demo"))
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "seed_cdes",
            "--development-database",
            "demo" if not arguments else "other",
            *arguments,
        ],
    )
    factory = MagicMock()
    monkeypatch.setattr(seed, "SessionLocal", factory)
    with pytest.raises(SystemExit, match=message):
        seed.main()
    factory.assert_not_called()


def test_seed_rejects_production_before_resolving_records(monkeypatch):
    # Even an explicitly confirmed command cannot create demo governance records in production mode.
    monkeypatch.setattr(seed, "application_environment", lambda: "PRODUCTION")
    db = MagicMock()
    with pytest.raises(RuntimeError, match="production"):
        seed.seed_cdes(db)
    db.scalars.assert_not_called()
