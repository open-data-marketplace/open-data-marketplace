"""Exercise immutable Rule snapshot relationships and constraints on isolated PostgreSQL."""

from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from typing import get_args
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.assets.model import Asset, AssetType
from app.business_rules.model import (
    BusinessRule,
    BusinessRuleDataQualityCheck,
    BusinessRuleLogicalAttribute,
    BusinessRuleLogicalEntity,
    BusinessRuleSeverity,
    BusinessRuleStatus,
    BusinessRuleType,
)
from app.core.database.base import Base
from app.core.database.session import engine
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.domains.model import Domain
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
)
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


@pytest.fixture
def db(mysql_catalogue) -> Iterator[Session]:
    # Every test rolls back its own catalogue records; no development data is touched.
    catalogue, _config = mysql_catalogue
    with Session(catalogue) as session:
        yield session
        session.rollback()


def _user(db: Session) -> User:
    identity = uuid4().hex
    user = User(
        username=f"rule-{identity}",
        password="test-only",
        email=f"{identity}@example.test",
    )
    db.add(user)
    db.flush()
    return user


@pytest.fixture
def rule(db: Session) -> BusinessRule:
    # Domain, owner, steward and attribution remain separate governance identities.
    creator, owner, steward = (_user(db) for _ in range(3))
    domain = Domain(
        name="Customer", description="Governance", functional_owner_id=creator.id
    )
    db.add(domain)
    db.flush()
    rule = BusinessRule(
        rule_key=f"BR-{uuid4().hex}",
        version=1,
        name="Dates must be consistent",
        code="BR-DATES",
        rule_type="VALIDATION",
        data_domain=domain,
        owner=owner,
        steward=steward,
        created_by=creator,
    )
    db.add(rule)
    db.flush()
    return rule


def _subjects(
    db: Session,
) -> tuple[list[LogicalEntity], list[LogicalAttribute], list[DataQualityCheck]]:
    # Applicability may cross logical models; each implementing Check still owns exactly one Asset.
    models = [
        LogicalDataModel(name=name, code=uuid4().hex) for name in ("Customer", "Policy")
    ]
    entities = [
        LogicalEntity(logical_data_model=model, name="Party", code="PARTY")
        for model in models
    ]
    attributes = [
        LogicalAttribute(logical_entity=entities[0], name="Start", code="START"),
        LogicalAttribute(logical_entity=entities[0], name="End", code="END"),
        LogicalAttribute(
            logical_entity=entities[1], name="Effective", code="EFFECTIVE"
        ),
    ]
    asset_type = AssetType(code=uuid4().hex, name="Rule test type")
    db.add_all([*models, *entities, *attributes, asset_type])
    db.flush()
    assets = [
        Asset(asset_type_id=asset_type.id, name=name)
        for name in ("Customer table", "Policy table")
    ]
    db.add_all(assets)
    db.flush()
    checks = [
        DataQualityCheck(asset=asset, name="Date consistency") for asset in assets
    ]
    db.add_all(checks)
    db.flush()
    return entities, attributes, checks


def _next(rule: BusinessRule, **fields: object) -> BusinessRule:
    # Tests create complete rows explicitly; no production version-creation workflow is introduced.
    return BusinessRule(
        **{
            "rule_key": rule.rule_key,
            "version": rule.version + 1,
            "name": rule.name,
            "code": rule.code,
            "rule_type": rule.rule_type,
            "data_domain_id": rule.data_domain_id,
            "owner_id": rule.owner_id,
            "steward_id": rule.steward_id,
            "created_by_id": rule.created_by_id,
            "previous_version_id": rule.id,
            **fields,
        }
    )


def _reject(db: Session, record: Base, *, delete: bool = False) -> None:
    # Savepoints keep an expected database rejection from invalidating the surrounding fixture.
    with pytest.raises(DBAPIError) as error, db.begin_nested():
        if delete:
            db.delete(record)
        else:
            db.add(record)
        db.flush()
    # PostgreSQL reports immediate RESTRICT rejection separately from a general foreign-key violation.
    assert getattr(error.value.orig, "sqlstate", None) in {
        "23001",
        "23502",
        "23505",
        "23503",
        "23514",
    }


def test_complete_versions_round_trip_chain_and_historical_domain_assignments(
    db: Session, rule: BusinessRule
) -> None:
    first_id = rule.id
    other_domain = Domain(
        name="Enterprise",
        description="Reassigned governance",
        functional_owner_id=rule.created_by_id,
    )
    db.add(other_domain)
    db.flush()
    second = _next(
        rule,
        data_domain_id=other_domain.id,
        name="Updated requirement",
        description="Second complete snapshot",
        expression="end >= start",
        expression_language="pseudo_code",
        status="published",
        severity="high",
        change_reason="Clarified applicability",
        owner_id=None,
        steward_id=None,
    )
    db.add(second)
    db.flush()
    second_id = second.id
    db.expire_all()
    first = db.scalars(
        select(BusinessRule)
        .where(BusinessRule.id == first_id)
        .options(
            joinedload(BusinessRule.data_domain),
            joinedload(BusinessRule.owner),
            joinedload(BusinessRule.steward),
            joinedload(BusinessRule.created_by),
            selectinload(BusinessRule.next_versions),
        )
    ).one()
    latest = db.scalars(
        select(BusinessRule)
        .where(BusinessRule.id == second_id)
        .options(
            joinedload(BusinessRule.previous_version),
            joinedload(BusinessRule.data_domain),
        )
    ).one()
    assert first.previous_version_id is None and first.version == 1
    assert [row.id for row in first.next_versions] == [second_id]
    assert latest.previous_version is first and latest.version == 2
    assert first.rule_key == latest.rule_key and first.code == latest.code
    assert (
        first.data_domain.name == "Customer" and latest.data_domain.name == "Enterprise"
    )
    assert (
        first.name == "Dates must be consistent"
        and latest.name == "Updated requirement"
    )
    assert first.expression is None and first.expression_language is None
    assert (
        latest.expression == "end >= start"
        and latest.expression_language == "pseudo_code"
    )
    assert latest.change_reason == "Clarified applicability"
    assert first.status == "draft" and first.severity == "medium"
    assert latest.status == "published" and latest.severity == "high"
    assert (
        first.owner is not None
        and first.steward is not None
        and first.created_by is not None
    )
    assert latest.owner_id is None and latest.steward_id is None
    customer = db.scalars(
        select(Domain)
        .where(Domain.id == first.data_domain_id)
        .options(selectinload(Domain.business_rules))
    ).one()
    enterprise = db.scalars(
        select(Domain)
        .where(Domain.id == latest.data_domain_id)
        .options(selectinload(Domain.business_rules))
    ).one()
    assert [item.id for item in customer.business_rules] == [first_id]
    assert [item.id for item in enterprise.business_rules] == [second_id]
    # Loaded descendants do not permit ORM nullification of their predecessor during deletion.
    _reject(db, first, delete=True)


def test_latest_and_latest_published_queries_keep_functional_history(
    db: Session, rule: BusinessRule
) -> None:
    second = _next(rule, status="published")
    db.add(second)
    db.flush()
    third = _next(second, status="retired")
    db.add(third)
    db.flush()
    statement = (
        select(BusinessRule)
        .where(BusinessRule.rule_key == rule.rule_key)
        .order_by(BusinessRule.version.desc())
        .limit(1)
    )
    assert db.scalar(statement) is third
    assert db.scalar(statement.where(BusinessRule.status == "published")) is second
    assert rule.status == "draft" and second.status == "published"


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", 0),
        ("version", -1),
        ("data_domain_id", None),
        ("data_domain_id", 2147483647),
        ("created_by_id", None),
        ("created_by_id", 2147483647),
        ("owner_id", 2147483647),
        ("steward_id", 2147483647),
        ("previous_version_id", 2147483647),
    ],
)
def test_invalid_versions_and_missing_or_dangling_governance_are_rejected(
    db: Session, rule: BusinessRule, field: str, value: int | None
) -> None:
    _reject(db, _next(rule, **{field: value}))


def test_version_uniqueness_allows_repeated_names_codes_and_other_rule_histories(
    db: Session, rule: BusinessRule
) -> None:
    _reject(db, _next(rule, version=1))
    second = _next(rule)
    other_rule = _next(
        rule, rule_key=f"BR-{uuid4().hex}", version=1, previous_version_id=None
    )
    db.add_all([second, other_rule])
    db.flush()
    assert second.code == rule.code == other_rule.code
    assert second.name == rule.name == other_rule.name
    assert second.rule_key == rule.rule_key != other_rule.rule_key


@pytest.mark.parametrize(
    "column,value",
    [
        *[("rule_type", value) for value in get_args(BusinessRuleType)],
        *[("status", value) for value in get_args(BusinessRuleStatus)],
        *[("severity", value) for value in get_args(BusinessRuleSeverity)],
    ],
)
def test_controlled_values_persist_and_round_trip(
    db: Session, rule: BusinessRule, column: str, value: str
) -> None:
    record = _next(rule, **{column: value})
    db.add(record)
    db.flush()
    db.expire(record)
    assert getattr(record, column) == value


def test_applicability_and_check_mappings_are_many_to_many_and_version_specific(
    db: Session, rule: BusinessRule
) -> None:
    entities, attributes, checks = _subjects(db)
    second = _next(rule)
    db.add(second)
    db.flush()
    db.add_all(
        [
            *[
                BusinessRuleLogicalEntity(business_rule=version, logical_entity=entity)
                for version in (rule, second)
                for entity in entities
            ],
            *[
                BusinessRuleLogicalAttribute(
                    business_rule=rule, logical_attribute=attribute
                )
                for attribute in attributes[:2]
            ],
            *[
                BusinessRuleLogicalAttribute(
                    business_rule=second, logical_attribute=attribute
                )
                for attribute in attributes
            ],
            BusinessRuleDataQualityCheck(
                business_rule=rule, data_quality_check=checks[0]
            ),
            *[
                BusinessRuleDataQualityCheck(
                    business_rule=second, data_quality_check=check
                )
                for check in checks
            ],
        ]
    )
    db.flush()
    first_id, second_id = rule.id, second.id
    db.expire_all()
    versions = db.scalars(
        select(BusinessRule)
        .where(BusinessRule.id.in_([first_id, second_id]))
        .order_by(BusinessRule.version)
        .options(
            selectinload(BusinessRule.logical_entity_links),
            selectinload(BusinessRule.logical_attribute_links),
            selectinload(BusinessRule.data_quality_check_links),
        )
    ).all()
    assert [
        link.logical_attribute_id for link in versions[0].logical_attribute_links
    ] == [a.id for a in attributes[:2]]
    assert {
        link.logical_attribute_id for link in versions[1].logical_attribute_links
    } == {a.id for a in attributes}
    assert (
        len(versions[0].logical_entity_links)
        == len(versions[1].logical_entity_links)
        == 2
    )
    assert (
        len(versions[0].data_quality_check_links) == 1
        and len(versions[1].data_quality_check_links) == 2
    )
    entity = db.scalars(
        select(LogicalEntity)
        .where(LogicalEntity.id == entities[0].id)
        .options(selectinload(LogicalEntity.business_rule_links))
    ).one()
    attribute = db.scalars(
        select(LogicalAttribute)
        .where(LogicalAttribute.id == attributes[0].id)
        .options(selectinload(LogicalAttribute.business_rule_links))
    ).one()
    check = db.scalars(
        select(DataQualityCheck)
        .where(DataQualityCheck.id == checks[0].id)
        .options(selectinload(DataQualityCheck.business_rule_links))
    ).one()
    assert (
        len(entity.business_rule_links)
        == len(attribute.business_rule_links)
        == len(check.business_rule_links)
        == 2
    )
    assert checks[0].asset_id != checks[1].asset_id
    assert {link.business_rule_id for link in check.business_rule_links} == {
        first_id,
        second_id,
    }


@pytest.mark.parametrize("kind", ["entity", "attribute", "check"])
def test_duplicate_links_are_rejected_and_mapping_deletion_preserves_parents(
    db: Session, rule: BusinessRule, kind: str
) -> None:
    entities, attributes, checks = _subjects(db)
    model, field, subject = {
        "entity": (BusinessRuleLogicalEntity, "logical_entity_id", entities[0]),
        "attribute": (
            BusinessRuleLogicalAttribute,
            "logical_attribute_id",
            attributes[0],
        ),
        "check": (BusinessRuleDataQualityCheck, "data_quality_check_id", checks[0]),
    }[kind]
    mapping = model(business_rule_id=rule.id, **{field: subject.id})
    db.add(mapping)
    db.flush()
    _reject(db, model(business_rule_id=rule.id, **{field: subject.id}))
    _reject(db, subject, delete=True)
    _reject(db, rule, delete=True)
    rule_id, subject_id, mapping_id = rule.id, subject.id, mapping.id
    db.delete(mapping)
    db.flush()
    assert db.get(model, mapping_id) is None
    assert db.get(BusinessRule, rule_id) is not None
    assert db.get(type(subject), subject_id) is not None


@pytest.mark.parametrize(
    "accountability", ["data_domain", "owner", "steward", "created_by"]
)
def test_history_restricts_domain_and_user_deletion(
    db: Session, rule: BusinessRule, accountability: str
) -> None:
    # All targets were explicitly assigned in the fixture, not inferred from logical subjects.
    _reject(db, getattr(rule, accountability), delete=True)


def test_rule_links_do_not_change_quality_evidence_or_physical_check_ownership(
    db: Session, rule: BusinessRule
) -> None:
    _entities, _attributes, checks = _subjects(db)
    timestamp = datetime(2026, 1, 1)
    execution = DataQualityExecution(execution_status="completed", started_at=timestamp)
    db.add(execution)
    db.flush()
    result = DataQualityResult(
        check=checks[0],
        execution=execution,
        outcome="pass",
        record_status="current",
        executed_at=timestamp,
    )
    assessment = DataQualityAssessment(
        asset_id=checks[0].asset_id,
        score=Decimal("100.00"),
        coverage=Decimal("100.00"),
        rag_status="green",
        record_status="current",
        policy_version="1",
        assessed_at=timestamp,
    )
    mapping = BusinessRuleDataQualityCheck(
        business_rule=rule, data_quality_check=checks[0]
    )
    db.add_all([result, assessment, mapping])
    db.flush()
    db.delete(mapping)
    db.flush()
    db.refresh(result)
    db.refresh(assessment)
    assert result.check_id == checks[0].id and result.execution_id == execution.id
    assert result.outcome == "pass" and assessment.score == Decimal("100.00")
    assert assessment.asset_id == checks[0].asset_id and checks[0].status == "active"
