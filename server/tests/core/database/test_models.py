from datetime import UTC, datetime

import pytest
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    Enum,
    Integer,
    String,
    Text,
    UniqueConstraint,
    update,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import ColumnDefault, DefaultClause

from app.activity.model import MarketplaceActivity
from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.business_terms.models.term import BusinessTerm
from app.business_values.model import BusinessValue
from app.core.database.base import Base
from app.core.database.model_registry import __all__ as registered_models
from app.data_products.model import DataProduct
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.use_cases.model import UseCase
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User


@pytest.mark.parametrize(
    "model",
    [
        User,
        Domain,
        ApplicationDomain,
        UserApplicationDomainResponsibility,
        UserDomainResponsibility,
        Glossary,
        BusinessTerm,
        DataProduct,
        MarketplaceActivity,
        UseCase,
        BusinessValue,
        DataQualityCheck,
        DataQualityExecution,
        DataQualityResult,
        DataQualityAssessment,
    ],
)
@pytest.mark.parametrize("timestamps", [{}, {"created_at": None, "updated_at": None}])
def test_new_models_always_have_timestamps(model, timestamps) -> None:
    before = datetime.now(UTC).replace(tzinfo=None)
    instance = model(**timestamps)
    after = datetime.now(UTC).replace(tzinfo=None)

    assert before <= instance.created_at <= after
    assert instance.updated_at == instance.created_at


@pytest.mark.parametrize(
    "model",
    [
        User,
        Domain,
        ApplicationDomain,
        UserApplicationDomainResponsibility,
        UserDomainResponsibility,
        Glossary,
        BusinessTerm,
        DataProduct,
        MarketplaceActivity,
        UseCase,
        BusinessValue,
        DataQualityCheck,
        DataQualityExecution,
        DataQualityResult,
        DataQualityAssessment,
    ],
)
def test_new_models_preserve_explicit_timestamps(model) -> None:
    created_at = datetime(2020, 1, 1, tzinfo=UTC).replace(tzinfo=None)
    updated_at = datetime(2021, 1, 1, tzinfo=UTC).replace(tzinfo=None)

    instance = model(created_at=created_at, updated_at=updated_at)

    assert instance.created_at == created_at
    assert instance.updated_at == updated_at


@pytest.mark.parametrize(
    "table", Base.metadata.tables.values(), ids=lambda table: table.name
)
def test_all_tables_end_with_automatically_maintained_timestamps(table) -> None:
    # PostgreSQL keeps UTC-naive microseconds; database triggers also protect raw writes.
    timestamp = "(clock_timestamp() AT TIME ZONE 'UTC')"
    assert list(table.columns.keys())[-2:] == ["created_at", "updated_at"]
    for name in ("created_at", "updated_at"):
        column = table.c[name]
        assert isinstance(column.type, DateTime)
        assert not column.nullable
    assert str(table.c.created_at.server_default.arg) == timestamp
    assert table.c.created_at.onupdate is None
    assert str(table.c.updated_at.server_default.arg) == timestamp
    update_timestamp = (
        timestamp
        if table.name == "data_issue_revision"
        else "timezone('UTC', clock_timestamp())"
    )
    assert (
        str(
            table.c.updated_at.onupdate.arg.compile(
                dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
            )
        )
        == update_timestamp
    )
    # OIDC attempts use a token digest as their key; every table still refreshes timestamps.
    key = next(iter(table.primary_key.columns))
    sql = str(
        update(table)
        .values({key: key})
        .compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    )
    assert f"updated_at={update_timestamp}" in sql
    assert "created_at=" not in sql


def test_user_domain_responsibility_constraints_and_roles() -> None:
    table = UserDomainResponsibility.__table__

    role_type = table.c.role.type
    assert isinstance(role_type, Enum)
    assert role_type.enums == ["steward", "lead_data_steward", "data_domain_owner"]
    assert role_type.validate_strings
    assert any(
        isinstance(constraint, UniqueConstraint)
        and tuple(column.name for column in constraint.columns)
        == ("user_id", "domain_id", "role")
        for constraint in table.constraints
    )
    assert table.c.domain_id.index
    assert table.c.user_id.index
    for column, target, ondelete in (
        (table.c.domain_id, Domain.__table__.c.id, "CASCADE"),
        (table.c.user_id, User.__table__.c.id, "CASCADE"),
        (table.c.created_by_user_id, User.__table__.c.id, "SET NULL"),
    ):
        foreign_key = next(iter(column.foreign_keys))
        assert foreign_key.column is target
        assert foreign_key.ondelete == ondelete


def test_data_product_lifecycle_has_safe_default_and_supported_values() -> None:
    # Products start as ideas and retain every supported governance lifecycle state.
    status = DataProduct.__table__.c.status
    status_type = status.type
    assert isinstance(status_type, Enum)
    assert status_type.enums == [
        "ideation",
        "design",
        "build",
        "published",
        "contained",
        "retired",
    ]
    assert status_type.validate_strings
    assert not status.nullable
    assert isinstance(status.default, ColumnDefault)
    assert isinstance(status.server_default, DefaultClause)
    assert status.default.arg == status.server_default.arg == "ideation"


def test_glossary_cross_glossary_settings_default_to_no_authority() -> None:
    # Creating a glossary grants no implicit permission to relate terms across glossaries.
    for name in (
        "allow_incoming_cross_glossary_relationships",
        "allow_outgoing_cross_glossary_relationships",
    ):
        column = Glossary.__table__.c[name]
        assert isinstance(column.type, Boolean)
        assert not column.nullable
        assert isinstance(column.default, ColumnDefault)
        assert column.default.arg is False
        assert isinstance(column.server_default, DefaultClause)
        assert str(column.server_default.arg) == "0"


def test_user_role_has_guest_default_and_only_supported_values() -> None:
    role = User.__table__.c.role
    role_type = role.type

    assert isinstance(role_type, Enum)
    assert role_type.enums == [
        "guest",
        "admin",
        "central_data_steward",
    ]
    assert role_type.validate_strings
    assert not role.nullable
    assert isinstance(role.default, ColumnDefault)
    assert isinstance(role.server_default, DefaultClause)
    assert role.default.arg == "guest"
    assert role.server_default.arg == "guest"


def test_user_name_fields_are_required_and_default_to_empty_strings() -> None:
    for column in (User.__table__.c.firstname, User.__table__.c.lastname):
        assert isinstance(column.type, String)
        assert column.type.length == 255
        assert not column.nullable
        assert isinstance(column.default, ColumnDefault)
        assert isinstance(column.server_default, DefaultClause)
        assert column.default.arg == ""
        assert column.server_default.arg == ""


def test_user_has_domain_responsibility_relationship_not_domain_assignment() -> None:
    assert "domain_id" not in User.__table__.c
    assert (
        User.domain_responsibilities.property.mapper.class_ is UserDomainResponsibility
    )
    assert User.roles_and_responsibilities.fget is not None


def test_domain_has_optional_parent_domain_reference() -> None:
    parent_domain_id = Domain.__table__.c.parent_domain_id
    foreign_key = next(iter(parent_domain_id.foreign_keys))

    assert parent_domain_id.nullable
    assert parent_domain_id.index
    assert foreign_key.column is Domain.__table__.c.id
    assert foreign_key.ondelete == "RESTRICT"


def test_each_model_is_defined_in_its_glossary_named_package() -> None:
    assert User.__module__ == "app.users.model"
    assert Domain.__module__ == "app.domains.model"
    assert Glossary.__module__ == "app.glossaries.model"
    assert BusinessTerm.__module__ == "app.business_terms.models.term"
    assert MarketplaceActivity.__module__ == "app.activity.model"
    assert DataQualityCheck.__module__ == "app.data_quality.model"
    assert DataQualityExecution.__module__ == "app.data_quality.model"
    assert DataQualityResult.__module__ == "app.data_quality.model"
    assert DataQualityAssessment.__module__ == "app.data_quality.model"


def test_registry_contains_every_model_once_on_the_shared_base() -> None:
    from sqlalchemy.orm import configure_mappers

    configure_mappers()
    mappers = list(Base.registry.mappers)
    # Agent and application subclasses share one physical identity table while retaining distinct typed mappers.
    assert len(mappers) == len(registered_models)
    inherited = {
        mapper.class_.__name__ for mapper in mappers if mapper.inherits is not None
    }
    assert inherited == {"ExternalAgent", "ExternalApplication"}
    assert len(mappers) == len(Base.metadata.tables) + len(inherited)
    assert {mapper.class_.__name__ for mapper in mappers} == set(registered_models)
    assert {mapper.local_table for mapper in mappers} == set(
        Base.metadata.tables.values()
    )
    assert all(mapper.class_.metadata is Base.metadata for mapper in mappers)


def test_data_quality_constraints_use_nullable_generated_current_keys() -> None:
    from app.data_quality.model import (
        DataQualityAssessment,
        DataQualityCheck,
        DataQualityExecution,
        DataQualityResult,
    )

    check = DataQualityCheck.__table__
    execution = DataQualityExecution.__table__
    result = DataQualityResult.__table__
    assessment = DataQualityAssessment.__table__

    assert check.c.external_instance_key.computed is not None
    assert execution.c.external_instance_key.computed is not None
    assert isinstance(result.c.current_check_id.computed, Computed)
    assert isinstance(assessment.c.current_asset_id.computed, Computed)
    result_unique_columns = {
        tuple(column.name for column in constraint.columns)
        for constraint in result.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assessment_unique_columns = {
        tuple(column.name for column in constraint.columns)
        for constraint in assessment.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("current_check_id",) in result_unique_columns
    assert ("execution_id", "check_id") in result_unique_columns
    assert ("current_asset_id",) in assessment_unique_columns
    assert any(
        isinstance(constraint, CheckConstraint)
        and "weight > 0" in str(constraint.sqltext)
        for constraint in check.constraints
    )


def test_marketplace_activity_fields_defaults_and_references() -> None:
    table = MarketplaceActivity.__table__
    assert table.name == "marketplace_activity"
    assert list(table.columns.keys()) == [
        "id",
        "user_id",
        "entity_type",
        "entity_id",
        "event_type",
        "timestamp",
        "created_at",
        "updated_at",
    ]
    assert table.c.id.primary_key
    assert table.c.id.autoincrement is True
    assert all(not column.nullable for column in table.columns)
    assert isinstance(table.c.entity_id.type, Integer)
    assert not table.c.entity_id.foreign_keys
    entity_type = table.c.entity_type.type
    event_type = table.c.event_type.type
    assert isinstance(entity_type, Enum)
    assert isinstance(event_type, Enum)
    assert entity_type.enums == [
        "data_product",
        "business_term",
        "domain",
        "glossary",
        "use_case",
    ]
    assert event_type.enums == ["view", "open", "favorite", "search_click"]
    assert entity_type.validate_strings
    assert event_type.validate_strings
    event_default = table.c.event_type.default
    event_server_default = table.c.event_type.server_default
    assert isinstance(event_default, ColumnDefault)
    assert isinstance(event_server_default, DefaultClause)
    assert event_default.arg == "view"
    assert event_server_default.arg == "view"
    assert isinstance(table.c.timestamp.type, DateTime)
    assert isinstance(table.c.timestamp.server_default, DefaultClause)
    assert (
        str(table.c.timestamp.server_default.arg)
        == "(clock_timestamp() AT TIME ZONE 'UTC')"
    )
    assert table.c.timestamp.onupdate is None
    assert table.c.user_id.index
    foreign_key = next(iter(table.c.user_id.foreign_keys))
    assert foreign_key.column is User.__table__.c.id
    assert foreign_key.ondelete == "RESTRICT"
    assert any(
        [column.name for column in index.columns] == ["entity_type", "entity_id"]
        for index in table.indexes
    )


def test_business_term_fields_defaults_and_references() -> None:
    table = BusinessTerm.__table__
    assert table.name == "business_term"
    assert set(table.columns.keys()) == {
        "id",
        "kind",
        "glossary_id",
        "referenced_business_concept_id",
        "reference_definition",
        "parent_id",
        "current",
        "version",
        "archived",
        "name",
        "definition",
        "status",
        "business_term_owner_id",
        "published_revision_id",
        "working_revision_id",
        "row_version",
        "created_at",
        "updated_at",
    }
    # Kind remains a single non-null choice on the shared catalogue identity.
    assert isinstance(table.c.kind.default, ColumnDefault)
    assert table.c.kind.default.arg == "business_term"
    assert isinstance(table.c.kind.type, Enum)
    assert set(table.c.kind.type.enums) == {
        "business_term",
        "business_object",
        "business_attribute",
    }
    assert table.c.id.primary_key
    assert table.c.id.autoincrement is True
    # A local reference stores its own context while the authoritative concept owns the shared fields.
    nullable_columns = {
        "parent_id",
        "published_revision_id",
        "working_revision_id",
        "referenced_business_concept_id",
        "reference_definition",
        "current",
        "version",
        "archived",
        "name",
        "definition",
        "status",
        "business_term_owner_id",
    }
    assert all(
        column.nullable == (column.name in nullable_columns) for column in table.columns
    )
    assert any(
        index.name == "ix_business_term_parent_id"
        and tuple(column.name for column in index.columns) == ("parent_id",)
        for index in table.indexes
    )
    parent_foreign_key = next(iter(table.c.parent_id.foreign_keys))
    assert parent_foreign_key.column is table.c.id
    assert parent_foreign_key.ondelete == "SET NULL"
    reference_foreign_key = next(
        iter(table.c.referenced_business_concept_id.foreign_keys)
    )
    assert reference_foreign_key.column is table.c.id
    assert reference_foreign_key.ondelete == "RESTRICT"
    assert isinstance(table.c.current.type, Boolean)
    assert isinstance(table.c.archived.type, Boolean)
    assert isinstance(table.c.version.type, Integer)
    assert isinstance(table.c.current.default, ColumnDefault)
    assert isinstance(table.c.archived.default, ColumnDefault)
    assert isinstance(table.c.version.default, ColumnDefault)
    assert table.c.current.default.arg is True
    assert table.c.archived.default.arg is False
    assert table.c.version.default.arg == 1
    assert isinstance(table.c.name.type, String)
    assert table.c.name.type.length == 255
    assert isinstance(table.c.definition.type, Text)
    assert table.c.definition.type.length is None
    assert (
        table.c.definition.type.compile(dialect=postgresql.dialect())
        == "TEXT COLLATE marketplace_ai_ci"
    )
    status_type = table.c.status.type
    assert isinstance(status_type, Enum)
    assert status_type.enums == ["draft", "published"]
    assert status_type.validate_strings
    assert isinstance(table.c.status.default, ColumnDefault)
    assert isinstance(table.c.status.server_default, DefaultClause)
    assert table.c.status.default.arg == "draft"
    assert table.c.status.server_default.arg == "draft"
    for column, target in (
        (table.c.glossary_id, Glossary.__table__.c.id),
        (table.c.business_term_owner_id, User.__table__.c.id),
    ):
        assert column.index
        foreign_key = next(iter(column.foreign_keys))
        assert foreign_key.column is target
        assert foreign_key.ondelete == "RESTRICT"


def test_domain_has_required_fields_and_owner_reference() -> None:
    table = Domain.__table__

    assert table.name == "domain"
    assert set(table.columns.keys()) == {
        "id",
        "name",
        "description",
        "functional_owner_id",
        "icon",
        "parent_domain_id",
        "created_at",
        "updated_at",
    }
    assert table.c.id.primary_key
    assert isinstance(table.c.name.type, String)
    assert table.c.name.type.length == 255
    assert isinstance(table.c.description.type, Text)
    assert all(
        not column.nullable
        for column in table.columns
        if column.name not in {"icon", "parent_domain_id"}
    )
    assert table.c.icon.nullable
    assert isinstance(table.c.icon.type, String)
    assert table.c.icon.type.length == 64
    assert table.c.functional_owner_id.index

    foreign_key = next(iter(table.c.functional_owner_id.foreign_keys))
    assert foreign_key.column is User.__table__.c.id
    assert foreign_key.ondelete == "RESTRICT"


def test_glossary_has_required_fields_and_references() -> None:
    table = Glossary.__table__

    assert table.name == "glossary"
    assert set(table.columns.keys()) == {
        "id",
        "is_collection",
        "name",
        "description",
        "domain_id",
        "glossary_owner_id",
        "status",
        "glossary_parent_id",
        "allow_incoming_cross_glossary_relationships",
        "allow_outgoing_cross_glossary_relationships",
        "created_at",
        "updated_at",
    }
    # Empty Collection intent is a durable flag, independent of container contents.
    assert isinstance(table.c.is_collection.default, ColumnDefault)
    assert table.c.is_collection.default.arg is False
    assert isinstance(table.c.is_collection.type, Boolean)
    assert table.c.id.primary_key
    assert table.c.id.autoincrement is True
    assert isinstance(table.c.name.type, String)
    assert table.c.name.type.length == 255
    assert isinstance(table.c.description.type, Text)
    assert all(
        not column.nullable
        for column in table.columns
        if column.name != "glossary_parent_id"
    )

    for column, target, constraint_name in (
        (table.c.domain_id, Domain.__table__.c.id, "fk_glossary_domain"),
        (table.c.glossary_owner_id, User.__table__.c.id, "fk_glossary_owner"),
    ):
        assert column.index
        foreign_key = next(iter(column.foreign_keys))
        assert foreign_key.column is target
        assert foreign_key.ondelete == "RESTRICT"
        constraint = foreign_key.constraint
        assert constraint is not None
        assert constraint.name is not None
        assert constraint.name == constraint_name
