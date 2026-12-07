"""Model-wide Attribute browsing keeps visibility, filtering and paging server-side."""

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.logical_data_models import browse_service
from app.logical_data_models.attribute_metadata import display_type
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
)
from app.logical_data_models.schemas import LogicalIdentifierFilter
from app.main import app


def _list_attributes(db: Session, entity_id: int | None):
    return browse_service.list_model_attributes(
        db,
        3,
        search="policy_%/",
        entity_id=entity_id,
        identifier=LogicalIdentifierFilter.BOTH,
        offset=10,
        limit=10,
    )


@pytest.mark.parametrize("entity_id", [None, 4])
def test_missing_model_stops_before_querying_attributes(entity_id: int | None) -> None:
    db = MagicMock(spec=Session)
    db.scalar.return_value = None
    with pytest.raises(HTTPException) as caught:
        _list_attributes(db, entity_id)
    assert caught.value.status_code == 404
    assert db.scalar.call_count == 1
    db.execute.assert_not_called()


def test_selected_entity_is_checked_within_published_model_before_reading_rows() -> (
    None
):
    db = MagicMock(spec=Session)
    db.scalar.side_effect = [LogicalDataModel(id=3), None]
    with pytest.raises(HTTPException) as caught:
        _list_attributes(db, 99)
    assert caught.value.status_code == 404
    statement = db.scalar.call_args.args[0]
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "logical_entity.id = 99" in sql
    assert "logical_entity.logical_data_model_id = 3" in sql
    assert "logical_entity.status = 'published'" in sql
    db.execute.assert_not_called()


@pytest.mark.parametrize("entity_id", [None, 4])
def test_rows_and_total_share_filters_and_query_count_is_bounded(
    entity_id: int | None,
) -> None:
    db = MagicMock(spec=Session)
    model = LogicalDataModel(id=3, name="Policy", code="POLICY", status="published")
    entity = LogicalEntity(
        id=4, logical_data_model_id=3, name="Policy", code="POLICY", status="published"
    )
    attribute = LogicalAttribute(
        id=5,
        logical_entity_id=4,
        name="Policy ID",
        code="POLICY_ID",
        data_type="DECIMAL",
        precision=18,
        scale=2,
        is_primary_identifier=True,
        is_foreign_identifier=True,
        is_mandatory=True,
        is_functionally_mandatory=False,
        is_personal_data=False,
        status="published",
    )
    db.scalar.side_effect = [model, entity, 32] if entity_id else [model, 32]
    db.execute.return_value.all.return_value = [(attribute, entity, None, None, None)]
    db.execute.return_value.one.return_value = (8, 62)
    result = _list_attributes(db, entity_id)
    assert db.scalar.call_count + db.execute.call_count == (5 if entity_id else 4)
    count_sql = str(
        db.scalar.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    row_sql = str(
        db.execute.call_args_list[0]
        .args[0]
        .compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    )
    assert (
        count_sql.split("WHERE ")[1] == row_sql.split("WHERE ")[1].split(" ORDER BY")[0]
    )
    assert "logical_entity.logical_data_model_id = 3" in count_sql
    assert "logical_entity.status = 'published'" in count_sql
    assert "logical_attribute.status = 'published'" in count_sql
    assert "logical_attribute.is_primary_identifier IS true" in count_sql
    assert "logical_attribute.is_foreign_identifier IS true" in count_sql
    assert (
        'marketplace_search_key(logical_attribute.definition COLLATE "C")' in count_sql
    )
    assert "LIMIT 10 OFFSET 10" in row_sql
    assert "logical_data_type.logical_data_model_id = 3" in row_sql
    assert result.model.entity_count == 8 and result.model.attribute_count == 62
    assert result.total == 32 and result.offset == 10 and result.limit == 10
    assert (
        result.selected_entity is not None
        if entity_id
        else result.selected_entity is None
    )
    item = result.items[0]
    assert item.entity.id == 4 and item.logical_entity_id == 4
    assert item.display_type == display_type("DECIMAL", None, 18, 2) == "DECIMAL(18,2)"
    assert item.is_primary_identifier and item.is_foreign_identifier
    assert item.is_mandatory and not item.is_functionally_mandatory
    assert item.logical_data_type is None


@pytest.mark.parametrize(
    "identifier,primary,foreign",
    [
        (LogicalIdentifierFilter.ALL, None, None),
        (LogicalIdentifierFilter.PRIMARY, True, None),
        (LogicalIdentifierFilter.FOREIGN, None, True),
        (LogicalIdentifierFilter.BOTH, True, True),
        (LogicalIdentifierFilter.NONE, False, False),
    ],
)
def test_identifier_predicates_use_explicit_persisted_flags(
    identifier: LogicalIdentifierFilter,
    primary: bool | None,
    foreign: bool | None,
) -> None:
    statement = select(LogicalAttribute.id).where(
        *browse_service._identifier_conditions(identifier)
    )
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    for column, flag in [("primary", primary), ("foreign", foreign)]:
        predicate = f"logical_attribute.is_{column}_identifier"
        assert (predicate in sql) == (flag is not None)
        if flag is not None:
            assert f"{predicate} IS {'true' if flag else 'false'}" in sql
    for field in ("is_primary_identifier", "is_foreign_identifier", "is_mandatory"):
        assert not LogicalAttribute.__table__.c[field].nullable


@pytest.mark.parametrize("entity_id", [None, 4])
def test_attribute_order_uses_nulls_last_then_identity_without_attribute_name(
    entity_id: int | None,
) -> None:
    statement = select(LogicalAttribute.id).order_by(
        *browse_service._model_attribute_ordering(entity_id)
    )
    sql = str(statement.compile(dialect=postgresql.dialect())).split("ORDER BY ")[1]
    assert sql.endswith(
        "logical_attribute.ordinal IS NULL ASC, logical_attribute.ordinal ASC, logical_attribute.id ASC"
    )
    assert "logical_attribute.name" not in sql
    assert ("logical_entity.ordinal IS NULL ASC" in sql) == (entity_id is None)


def test_model_attribute_route_requires_authentication() -> None:
    db = MagicMock(spec=Session)
    app.dependency_overrides[get_db] = lambda: db
    try:
        assert (
            TestClient(app).get("/logical-data-models/3/attributes").status_code == 401
        )
        db.scalar.assert_not_called()
        db.execute.assert_not_called()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "query",
    [
        "identifier=unknown",
        "entity_id=0",
        "entity_id=-1",
        "entity_id=abc",
        "limit=101",
        "limit=0",
        "offset=-1",
        f"search={'a' * 256}",
    ],
)
def test_model_attribute_route_validates_filters_before_queries(query: str) -> None:
    db = MagicMock(spec=Session)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: object()
    try:
        assert (
            TestClient(app)
            .get(f"/logical-data-models/3/attributes?{query}")
            .status_code
            == 422
        )
        db.scalar.assert_not_called()
    finally:
        app.dependency_overrides.clear()
