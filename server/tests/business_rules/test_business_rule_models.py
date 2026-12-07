"""Verify Business Rule metadata, mapper navigation and MySQL migration contracts."""

from datetime import UTC, datetime
from typing import get_args

import pytest
from sqlalchemy import (
    CheckConstraint,
    Enum,
    UniqueConstraint,
    inspect,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import configure_mappers

from app.audit.coverage import COVERAGE, Coverage
from app.business_rules.model import (
    BusinessRule,
    BusinessRuleDataQualityCheck,
    BusinessRuleLogicalAttribute,
    BusinessRuleLogicalEntity,
    BusinessRuleSeverity,
    BusinessRuleStatus,
    BusinessRuleType,
)
from app.core.database import model_registry
from app.core.database.base import Base
from app.data_quality.model import DataQualityCheck
from app.domains.model import Domain
from app.logical_data_models.model import LogicalAttribute, LogicalEntity
from app.users.model import User

MODELS = (
    BusinessRule,
    BusinessRuleLogicalEntity,
    BusinessRuleLogicalAttribute,
    BusinessRuleDataQualityCheck,
)


@pytest.mark.parametrize("model", MODELS)
def test_models_are_registered_with_shared_timestamps_and_restrictive_navigation(
    model: type[Base],
) -> None:
    configure_mappers()
    assert model.__name__ in model_registry.__all__
    assert Base.metadata.tables[model.__tablename__] is model.__table__
    before = datetime.now(UTC).replace(tzinfo=None)
    instance = model()
    assert before <= instance.created_at <= datetime.now(UTC).replace(tzinfo=None)
    assert instance.updated_at == instance.created_at
    assert list(model.__table__.columns.keys())[-2:] == ["created_at", "updated_at"]
    for column in ("created_at", "updated_at"):
        assert not model.__table__.c[column].nullable
    for relation in inspect(model).relationships:
        assert relation.back_populates is not None
        assert relation.lazy == "raise"
        assert "delete" not in relation.cascade
        assert "delete-orphan" not in relation.cascade


def test_accountability_foreign_keys_preserve_required_domain_and_creator() -> None:
    for column, target, nullable in [
        ("data_domain_id", Domain.__table__.c.id, False),
        ("owner_id", User.__table__.c.id, True),
        ("steward_id", User.__table__.c.id, True),
        ("created_by_id", User.__table__.c.id, False),
        ("previous_version_id", BusinessRule.__table__.c.id, True),
    ]:
        field = BusinessRule.__table__.c[column]
        fk = next(iter(field.foreign_keys))
        assert fk.column is target and fk.ondelete == "RESTRICT"
        assert field.nullable is nullable
    rule = BusinessRule(
        data_domain=Domain(), owner=User(), steward=User(), created_by=User()
    )
    assert rule in rule.data_domain.business_rules
    assert rule.owner is not None and rule in rule.owner.owned_business_rules
    assert rule.steward is not None and rule in rule.steward.stewarded_business_rules
    assert rule in rule.created_by.created_business_rules


def test_previous_version_is_backward_and_does_not_displace_other_rows() -> None:
    first = BusinessRule(rule_key="BR-POLICY", version=1, name="Same", code="BR-001")
    second = BusinessRule(
        rule_key=first.rule_key,
        version=2,
        name=first.name,
        code=first.code,
        previous_version=first,
    )
    assert second.previous_version is first and first.next_versions == [second]
    assert first.previous_version_id is None
    # Services must reject this competing candidate, not rely on an ORM backref rewriting history.
    competing = BusinessRule(previous_version=first)
    assert first.next_versions == [second, competing]
    assert second.previous_version is first


@pytest.mark.parametrize(
    "link,target,relation,target_column",
    [
        (
            BusinessRuleLogicalEntity,
            LogicalEntity,
            "logical_entity",
            "logical_entity_id",
        ),
        (
            BusinessRuleLogicalAttribute,
            LogicalAttribute,
            "logical_attribute",
            "logical_attribute_id",
        ),
        (
            BusinessRuleDataQualityCheck,
            DataQualityCheck,
            "data_quality_check",
            "data_quality_check_id",
        ),
    ],
)
def test_association_objects_keep_specific_rule_and_subject_navigation(
    link, target, relation: str, target_column: str
) -> None:
    rule = BusinessRule()
    subject = target()
    mapping = link(business_rule=rule, **{relation: subject})
    assert mapping.business_rule is rule
    assert mapping in subject.business_rule_links
    constraints = link.__table__.constraints
    assert any(
        isinstance(item, UniqueConstraint)
        and tuple(item.columns.keys()) == ("business_rule_id", target_column)
        for item in constraints
    )
    # The unique pair supplies the Rule prefix; the subject index covers reverse lookups.
    assert any(
        tuple(index.columns.keys()) == (target_column,)
        for index in link.__table__.indexes
    )
    for column in ("business_rule_id", target_column):
        assert not link.__table__.c[column].nullable
        fk = next(iter(link.__table__.c[column].foreign_keys))
        assert fk.ondelete == "RESTRICT"
    assert (
        next(iter(link.__table__.c[target_column].foreign_keys)).column
        is target.__table__.c.id
    )


def test_identity_and_indexes_are_version_specific_without_redundant_rule_key_index() -> (
    None
):
    table = BusinessRule.__table__
    unique_columns = {
        tuple(c.columns.keys())
        for c in table.constraints
        if isinstance(c, UniqueConstraint)
    }
    assert unique_columns == {("rule_key", "version")}
    assert {
        str(c.sqltext) for c in table.constraints if isinstance(c, CheckConstraint)
    } == {"version >= 1"}
    assert {tuple(index.columns.keys()) for index in table.indexes} == {
        ("code",),
        ("status",),
        ("rule_type",),
        ("severity",),
        ("data_domain_id",),
        ("owner_id",),
        ("steward_id",),
        ("previous_version_id",),
        ("created_by_id",),
    }
    for column in ("rule_key", "version", "name", "code", "rule_type"):
        assert not table.c[column].nullable
    assert all(
        table.c[column].nullable
        for column in (
            "description",
            "expression",
            "expression_language",
            "change_reason",
        )
    )
    assert "row_version" not in table.c
    assert not any("revision" in column for column in table.c.keys())
    assert not any(
        name.startswith("business_rule_revision") for name in Base.metadata.tables
    )
    assert inspect(BusinessRule).version_id_col is None
    # No direct physical or evidence-outcome relationships are introduced.
    assert {fk.target_fullname for fk in table.foreign_keys} == {
        "domain.id",
        "users.id",
        "business_rule.id",
    }


def test_versioned_tables_have_explicit_governed_audit_classification() -> None:
    # Snapshots are audited without retaining governed expression content centrally.
    for model in MODELS:
        policy = COVERAGE[model.__tablename__]
        assert policy.coverage in {Coverage.SPECIALIZED, Coverage.CHILD}
        assert policy.reason
    assert "expression" not in (COVERAGE["business_rule"].capture or ())


@pytest.mark.parametrize(
    "column,values",
    [
        ("rule_type", get_args(BusinessRuleType)),
        ("status", get_args(BusinessRuleStatus)),
        ("severity", get_args(BusinessRuleSeverity)),
    ],
)
def test_controlled_values_match_typed_contract_and_reject_invalid_strings(
    column: str, values: tuple[str, ...]
) -> None:
    enum = BusinessRule.__table__.c[column].type
    assert isinstance(enum, Enum) and enum.validate_strings
    assert enum.enums == list(values)
    bind = enum.bind_processor(postgresql.dialect())
    result = enum.result_processor(postgresql.dialect(), None)
    assert bind is not None and result is not None
    for value in values:
        assert result(bind(value)) == value
    with pytest.raises(LookupError):
        bind("not-a-business-rule-value")
