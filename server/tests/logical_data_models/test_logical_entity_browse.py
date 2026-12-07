"""Verify browse boundaries and additive overview contracts without a live catalogue."""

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
from app.logical_data_models.model import LogicalEntity
from app.logical_data_models.schemas import (
    LogicalDataModelBrowseContext,
    LogicalEntityBrowseItem,
    LogicalEntityBrowsePage,
)
from app.main import app


def test_identifier_aggregation_counts_published_flags_independently() -> None:
    # Separate conditional sums preserve dual-flag Attributes and never multiply joined rows.
    statement = browse_service._published_attribute_counts_by_entity().select()
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "sum(CASE WHEN logical_attribute.is_primary_identifier" in sql
    assert "sum(CASE WHEN logical_attribute.is_foreign_identifier" in sql
    assert "logical_attribute.status = 'published'" in sql
    assert "GROUP BY logical_attribute.logical_entity_id" in sql
    assert "JOIN" not in sql


def test_entity_order_keeps_a_stable_identity_tiebreaker() -> None:
    statement = select(LogicalEntity.id).order_by(
        *browse_service._entity_ordering("ordinal", "asc")
    )
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert sql.endswith(
        "ORDER BY logical_entity.ordinal IS NULL ASC, logical_entity.ordinal ASC, "
        "logical_entity.name ASC, logical_entity.id"
    )


@pytest.mark.parametrize("kind", ["entities", "attributes"])
def test_missing_or_unpublished_parent_stops_before_reading_children(kind: str) -> None:
    db = MagicMock(spec=Session)
    db.scalar.return_value = None
    with pytest.raises(HTTPException) as caught:
        if kind == "entities":
            browse_service.list_logical_entities(
                db,
                3,
                search="",
                sort_by="ordinal",
                sort_direction="asc",
                offset=0,
                limit=25,
            )
        else:
            browse_service.list_logical_attributes(
                db,
                3,
                search="",
                sort_by="ordinal",
                sort_direction="asc",
                offset=0,
                limit=25,
            )
    assert caught.value.status_code == 404
    db.execute.assert_not_called()


@pytest.mark.parametrize(
    "path", ["/logical-data-models/3/entities", "/logical-entities/4/attributes"]
)
def test_browse_requires_authentication_before_database_reads(path: str) -> None:
    db = MagicMock(spec=Session)
    app.dependency_overrides[get_db] = lambda: db
    try:
        assert TestClient(app).get(path).status_code == 401
        db.execute.assert_not_called()
        db.scalar.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_overview_response_keeps_counts_and_model_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Existing paging fields stay intact while new fields describe actual published counts.
    result = LogicalEntityBrowsePage(
        model=LogicalDataModelBrowseContext.model_validate(
            {
                "id": 3,
                "name": "Policy",
                "code": "POLICY",
                "status": "published",
                "entity_count": 9,
                "attribute_count": 64,
            }
        ),
        items=[
            LogicalEntityBrowseItem.model_validate(
                {
                    "id": 4,
                    "logical_data_model_id": 3,
                    "name": "Policy",
                    "code": "POLICY",
                    "definition": None,
                    "status": "published",
                    "ordinal": 0,
                    "attribute_count": 3,
                    "primary_identifier_attribute_count": 1,
                    "foreign_identifier_attribute_count": 2,
                }
            )
        ],
        total=1,
        offset=0,
        limit=25,
    )
    lookup = MagicMock(return_value=result)
    monkeypatch.setattr(browse_service, "list_logical_entities", lookup)
    app.dependency_overrides[get_db] = lambda: MagicMock(spec=Session)
    app.dependency_overrides[get_current_user] = lambda: object()
    try:
        response = TestClient(app).get("/logical-data-models/3/entities?search=policy")
        assert response.status_code == 200
        assert response.json() == result.model_dump()
        assert lookup.call_args.kwargs["search"] == "policy"
        assert (
            TestClient(app).get("/logical-data-models/3/entities?limit=101").status_code
            == 422
        )
    finally:
        app.dependency_overrides.clear()
