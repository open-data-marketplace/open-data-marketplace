"""Validate the reviewable portfolios and seed boundaries without a database."""

import sys
from dataclasses import replace
from unittest.mock import Mock

import pytest
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.data_quality.model import DataQualityCheck
from app.users.model import User
from scripts import seed_business_rules as seed
from scripts.reference_business_rules import PORTFOLIOS, rule_key, validate_definitions
from scripts.reference_unity_domain_catalogs import SOURCE_CODE
from scripts.seed_dap_technical_assets import SEED_METADATA_KEY, SEED_VERSION
from scripts.seed_domain_data_quality import INSTANCE, MARKER, PROVIDER, _identity
from scripts.seed_reference_data import DOMAINS


@pytest.mark.parametrize("domain", [definition.key for definition in DOMAINS])
def test_portfolios_cover_actual_domains_with_varied_content(domain: str) -> None:
    validate_definitions()
    rules = PORTFOLIOS[domain]
    assert len(rules) == 12
    assert len({rule_key(domain, rule) for rule in rules}) == 12
    assert len({rule.rule_type for rule in rules}) >= 5
    assert len({rule.severity for rule in rules}) >= 2
    assert sum(bool(rule.checks) for rule in rules) == 4
    candidates = seed.check_candidates()
    assert all((domain, *key) in candidates for rule in rules for key in rule.checks)
    assert all(len(rule.requirement) >= 80 for rule in rules)
    for rule in rules:
        values = seed._values(domain, rule, seed.Accountability(1, 2, 3, 4))
        assert values["version"] == 1
        assert values["previous_version_id"] is None
        assert values["status"] == "published"
        assert values["code"] == values["rule_key"]
        assert values["owner_id"] == 2 and values["steward_id"] == 3
        assert values["created_by_id"] == 4


def test_multi_attribute_and_cross_model_links_are_explicit() -> None:
    nonlife = {rule.key: rule for rule in PORTFOLIOS["nonlife"]}
    assert len(nonlife["COVERAGE-PERIOD"].attributes) == 4
    assert len(nonlife["INCURRED-LOSS"].attributes) == 4
    cross = nonlife["CLAIM-POLICY"]
    assert len({model for model, _ in cross.entities}) == 2
    entities = {key: index for index, key in enumerate(cross.entities, 1)}
    attributes = {key: index for index, key in enumerate(cross.attributes, 10)}
    targets = seed._links("nonlife", cross, entities, attributes, {})
    assert targets == seed.Links((1, 2), (10, 11), ())
    attribute_only = nonlife["NOTIFICATION-DATE"]
    mapped = seed._links(
        "nonlife", attribute_only, {}, {attribute_only.attributes[0]: 7}, {}
    )
    assert mapped.entities == ()  # Attribute links never infer containing-entity links.
    assert mapped.attributes == (7,)


def test_optional_targets_warn_but_leave_core_rule_valid(
    caplog: pytest.LogCaptureFixture,
) -> None:
    definition = PORTFOLIOS["customer"][2]
    assert seed._links("customer", definition, {}, {}, {}) == seed.Links((), (), ())
    assert "Optional Logical Entity" in caplog.text
    assert "Optional Logical Attribute" in caplog.text
    assert "Optional Check unmapped" in caplog.text


@pytest.mark.parametrize(
    "field", ["name", "definition", "check_type", "status", "description", "domain"]
)
def test_check_semantics_conflicts_are_not_mapped(
    field: str, caplog: pytest.LogCaptureFixture
) -> None:
    key = ("customer", "customer_profile", "identifier_present")
    qualified, spec = seed.check_candidates()[key]
    asset = Asset(
        id=11,
        name="customer_profile",
        source_system_id=1,
        asset_type_id=1,
        status="active",
        external_qualified_name=qualified,
        metadata_json={SEED_METADATA_KEY: SEED_VERSION},
    )
    check = DataQualityCheck(
        id=13,
        asset_id=11,
        name=spec.name,
        definition=spec.definition,
        check_type=spec.check_type,
        status=spec.status,
        description=MARKER,
        provider=PROVIDER,
        external_instance=INSTANCE,
        external_check_id=_identity(asset, spec),
    )
    db = Mock(spec=Session)
    db.execute.return_value = [(asset, SOURCE_CODE, 1)]
    db.scalars.return_value = [check]
    accounts = {domain.key: seed.Accountability(1, 2, 3, 4) for domain in DOMAINS}
    assert seed._check_targets(db, accounts)[key] == 13
    if field == "domain":
        accounts["customer"] = seed.Accountability(99, 2, 3, 4)
    else:
        setattr(check, field, "conflicting")
    assert key not in seed._check_targets(db, accounts)
    assert "identity/semantics conflict" in caplog.text
    db.add.assert_not_called()
    db.commit.assert_not_called()


def test_invalid_logical_reference_fails_before_writes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalid = replace(
        PORTFOLIOS["customer"][0], entities=(("NONEXISTENT", "CUSTOMER"),)
    )
    monkeypatch.setitem(PORTFOLIOS, "customer", (invalid, *PORTFOLIOS["customer"][1:]))
    with pytest.raises(ValueError, match="Invalid Business Rule"):
        validate_definitions()


def test_seed_refuses_active_transaction() -> None:
    db = Mock(spec=Session)
    db.in_transaction.return_value = True
    with pytest.raises(RuntimeError, match="idle session"):
        seed.seed(db)
    db.begin.assert_not_called()


def test_missing_administrator_is_core_prerequisite_failure() -> None:
    db = Mock(spec=Session)
    db.scalar.return_value = None
    with pytest.raises(RuntimeError, match="administrator"):
        seed._accountability(db)
    db.add.assert_not_called()


def test_missing_domain_is_core_prerequisite_failure() -> None:
    db = Mock(spec=Session)
    db.scalar.side_effect = [User(username="john.doe"), None]
    with pytest.raises(RuntimeError, match="Missing Data Domain"):
        seed._accountability(db)
    db.add.assert_not_called()


@pytest.mark.parametrize(
    ("arguments", "environment", "message"),
    [
        (["--database-name", "wrong", "--confirm"], "DEVELOPMENT", "match DB_NAME"),
        (["--database-name", "configured", "--confirm"], "PRODUCTION", "production"),
        (["--database-name", "configured"], "DEVELOPMENT", "Re-run with --confirm"),
    ],
)
def test_cli_requires_safe_acknowledgement(
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    environment: str,
    message: str,
) -> None:
    monkeypatch.setattr(sys, "argv", ["seed_business_rules", *arguments])
    monkeypatch.setattr(seed, "application_environment", lambda: environment)
    monkeypatch.setattr(seed, "engine", Mock(url=Mock(database="configured")))
    sessions = Mock()
    monkeypatch.setattr(seed, "SessionLocal", sessions)
    with pytest.raises(SystemExit, match=message):
        seed.main()
    sessions.assert_not_called()
