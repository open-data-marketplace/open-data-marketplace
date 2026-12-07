"""Exercise additive seed snapshots, source-scoped links and rollback on PostgreSQL."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.assets.default_metamodel import seed_default_metamodel
from app.assets.model import Asset, AssetType
from app.business_rules.model import (
    BusinessRule,
    BusinessRuleDataQualityCheck,
    BusinessRuleLogicalAttribute,
    BusinessRuleLogicalEntity,
)
from app.core.database.session import engine
from app.data_quality.model import DataQualityCheck
from app.domains.model import Domain
from app.source_systems.model import SourceSystem
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts import seed_business_rules as seed
from scripts.reference_business_rules import PORTFOLIOS, rule_key
from scripts.reference_unity_domain_catalogs import SOURCE_CODE, SOURCE_NAME
from scripts.seed_dap_technical_assets import SEED_METADATA_KEY, SEED_VERSION
from scripts.seed_domain_data_quality import INSTANCE, MARKER, PROVIDER, _identity
from scripts.seed_logical_data_models import seed as seed_logical
from scripts.seed_reference_data import DOMAINS, username
from tests.conftest import isolated_catalogue

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database",
)


@pytest.fixture
def mysql_catalogue():
    # Each governed-rule scenario needs an independent catalogue, including its committed version history.
    with isolated_catalogue("_isolated_test") as catalogue:
        yield catalogue


def _prerequisites(catalogue: Engine, *, optional: bool = True) -> None:
    """Create real prerequisite identities, never run a destructive seed on application data."""
    with Session(catalogue) as db, db.begin():
        admin = User(
            username="john.doe",
            password="test",
            email="admin@example.test",
            role="admin",
        )
        db.add(admin)
        db.flush()
        domains = {}
        for definition in DOMAINS:
            owner = User(
                username=username(definition, 0),
                password="test",
                email=f"{definition.key}.owner@example.test",
            )
            steward = User(
                username=username(definition, 1),
                password="test",
                email=f"{definition.key}.lead@example.test",
            )
            db.add_all([owner, steward])
            db.flush()
            domain = Domain(
                name=definition.name,
                description=definition.description,
                functional_owner_id=owner.id,
            )
            db.add(domain)
            db.flush()
            domains[definition.key] = domain.id
            db.add(
                UserDomainResponsibility(
                    user_id=steward.id,
                    domain_id=domain.id,
                    role="lead_data_steward",
                    created_by_user_id=admin.id,
                )
            )
        db.add(
            BusinessRule(
                rule_key="CURATED-UNRELATED",
                version=1,
                name="Curated policy",
                code="CURATED",
                rule_type="OTHER",
                severity="low",
                status="draft",
                data_domain_id=domains["customer"],
                created_by_id=admin.id,
            )
        )
        if not optional:
            return
        seed_default_metamodel(db.connection())
        table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        assert table_type is not None
        # One shared source exercises source identity and per-Asset domain checks independently.
        source = SourceSystem(code=SOURCE_CODE, name=SOURCE_NAME, source_type="mysql")
        db.add(source)
        db.flush()
        assets = {}
        candidates = seed.check_candidates()
        requested = {
            (domain, *key)
            for domain, rules in PORTFOLIOS.items()
            for rule in rules
            for key in rule.checks
        }
        for domain, table, check_key in sorted(requested):
            qualified, spec = candidates[domain, table, check_key]
            asset = assets.get(qualified)
            if asset is None:
                asset = Asset(
                    name=table,
                    asset_type_id=table_type.id,
                    source_system_id=source.id,
                    data_domain_id=domains[domain],
                    status="active",
                    origin="discovered",
                    external_qualified_name=qualified,
                    metadata_json={SEED_METADATA_KEY: SEED_VERSION},
                )
                db.add(asset)
                db.flush()
                assets[qualified] = asset
            db.add(
                DataQualityCheck(
                    asset_id=asset.id,
                    provider=PROVIDER,
                    external_instance=INSTANCE,
                    external_check_id=_identity(asset, spec),
                    name=spec.name,
                    description=MARKER,
                    definition=spec.definition,
                    check_type=spec.check_type,
                    severity=spec.severity,
                    weight=spec.weight,
                    status=spec.status,
                )
            )
    with Session(catalogue) as db:
        seed_logical(db)


def _counts(db: Session) -> tuple[int | None, ...]:
    return tuple(
        db.scalar(select(func.count(model.id)))
        for model in (
            BusinessRule,
            BusinessRuleLogicalEntity,
            BusinessRuleLogicalAttribute,
            BusinessRuleDataQualityCheck,
            DataQualityCheck,
            Asset,
            Domain,
            User,
        )
    )


def test_additive_seed_is_idempotent_with_exact_links_and_accountability(
    mysql_catalogue,
) -> None:
    catalogue, _ = mysql_catalogue
    _prerequisites(catalogue)
    with Session(catalogue) as db:
        first = seed.seed(db)
        counts = _counts(db)
        db.rollback()
        second = seed.seed(db)
        expected_rules = sum(len(rules) for rules in PORTFOLIOS.values())
        assert first["created"] == expected_rules and second["created"] == 0
        assert first["domains"] == second["domains"]
        assert counts == _counts(db)
        assert counts[0] == expected_rules + 1
        db.rollback()
        accounts = seed._accountability(db)
        entities, attributes = seed._logical_targets(db)
        checks = seed._check_targets(db, accounts)
        links = seed._existing_links(db)
        for domain, definitions in PORTFOLIOS.items():
            for definition in definitions:
                row = db.scalar(
                    select(BusinessRule).where(
                        BusinessRule.rule_key == rule_key(domain, definition)
                    )
                )
                assert (
                    row is not None
                    and row.version == 1
                    and row.previous_version_id is None
                )
                assert row.owner_id == accounts[domain].owner_id
                assert row.steward_id == accounts[domain].steward_id
                assert row.created_by_id == accounts[domain].creator_id
                assert seed._same_links(
                    links.get(row.id, seed.Links((), (), ())),
                    seed._links(domain, definition, entities, attributes, checks),
                )
        assert (
            db.scalar(
                select(func.count(BusinessRule.id)).where(
                    BusinessRule.rule_key == "CURATED-UNRELATED"
                )
            )
            == 1
        )
        mapped = db.scalar(select(BusinessRuleDataQualityCheck).limit(1))
        assert mapped is not None
        check_id = mapped.data_quality_check_id
        db.delete(mapped)
        db.commit()
        assert db.get(DataQualityCheck, check_id) is not None


def test_optional_absence_keeps_all_core_rules(mysql_catalogue) -> None:
    catalogue, _ = mysql_catalogue
    _prerequisites(catalogue, optional=False)
    with Session(catalogue) as db:
        first = seed.seed(db)
        expected_rules = sum(len(rules) for rules in PORTFOLIOS.values())
        assert first["created"] == expected_rules
        assert _counts(db)[:4] == (expected_rules + 1, 0, 0, 0)
        db.rollback()
        assert seed.seed(db)["created"] == 0


def test_curated_baseline_rolls_back_new_rules_without_overwrite(
    mysql_catalogue,
) -> None:
    catalogue, _ = mysql_catalogue
    _prerequisites(catalogue, optional=False)
    with Session(catalogue) as db:
        seed.seed(db)
        row = db.scalar(
            select(BusinessRule).where(
                BusinessRule.rule_key == rule_key("finance", PORTFOLIOS["finance"][0])
            )
        )
        missing = db.scalar(
            select(BusinessRule).where(
                BusinessRule.rule_key == rule_key("customer", PORTFOLIOS["customer"][0])
            )
        )
        assert row is not None and missing is not None
        row.name = "Curated finance requirement"
        db.delete(missing)
        db.commit()
        with pytest.raises(RuntimeError, match="curated"):
            seed.seed(db)
        assert db.scalar(select(func.count(BusinessRule.id))) == sum(
            len(rules) for rules in PORTFOLIOS.values()
        )
        preserved = db.get(BusinessRule, row.id)
        assert preserved is not None and preserved.name == "Curated finance requirement"


def test_later_versions_are_preserved_and_not_duplicated(mysql_catalogue) -> None:
    catalogue, _ = mysql_catalogue
    _prerequisites(catalogue, optional=False)
    with Session(catalogue) as db:
        seed.seed(db)
        account = seed._accountability(db)["customer"]
        definition = PORTFOLIOS["customer"][0]
        baseline = db.scalar(
            select(BusinessRule).where(
                BusinessRule.rule_key == rule_key("customer", definition)
            )
        )
        assert baseline is not None
        values = seed._values("customer", definition, account)
        values.update(
            version=2,
            previous_version_id=baseline.id,
            status="draft",
            name="Curated successor",
        )
        db.add(BusinessRule(**values))
        db.commit()
        report = seed.seed(db)
        assert report["created"] == 0
        assert (
            db.scalar(select(func.count(BusinessRule.id)))
            == sum(len(rules) for rules in PORTFOLIOS.values()) + 2
        )
        assert (
            db.scalar(
                select(func.count(BusinessRule.id)).where(BusinessRule.version == 2)
            )
            == 1
        )
