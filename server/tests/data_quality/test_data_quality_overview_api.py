"""Verify the Asset inventory uses filtered, server-side Data Quality projections."""

from datetime import datetime
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.assets.model import Asset
from app.core.database.session import get_db
from app.core.dependencies import get_catalogue_reader
from app.data_quality import service
from app.main import app
from app.users.model import User

client = TestClient(app)
ASSESSED_AT = datetime(2026, 10, 27, 12, 0)


class Result:
    def __init__(self, rows=(), one=()):
        self.rows = rows
        self.one_row = one

    def all(self):
        return self.rows

    def one(self):
        return self.one_row

    def __iter__(self):
        return iter(self.rows)


@pytest.fixture
def inventory_session(monkeypatch: pytest.MonkeyPatch):
    asset = Asset(
        id=5,
        asset_type_id=1,
        name="orders",
        display_name="Orders",
        description="Order records",
        status="active",
        origin="manual",
        source_system_id=None,
        external_id=None,
        external_qualified_name="warehouse.orders",
        external_url=None,
        metadata_json=None,
        created_at=ASSESSED_AT,
        updated_at=ASSESSED_AT,
        first_discovered_at=None,
        last_seen_at=None,
        metadata_updated_at=None,
    )
    row = (
        asset,
        "Table",
        None,
        None,
        None,
        Decimal("96.00"),
        Decimal("100.00"),
        "green",
        ASSESSED_AT,
        2,
        2,
        0,
        0,
        0,
        ASSESSED_AT,
        3,
    )
    session = MagicMock()
    session.execute.side_effect = [
        Result(one=(7, 4, 8, 2, 1, 1, 3, Decimal("82.50"), Decimal("76.25"))),
        Result(rows=[row]),
    ]
    session.scalar.return_value = 1
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_catalogue_reader] = lambda: User(id=1, role="admin")
    try:
        yield session
    finally:
        app.dependency_overrides.clear()


def sql_of(statement) -> str:
    return str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )


def test_inventory_returns_quality_summary_and_server_sorted_asset_rows(
    inventory_session,
) -> None:
    response = client.get(
        "/data-quality/overview?asset_type_id=1&statuses=active"
        "&rag_status=green&sort_by=score&sort_direction=desc"
        "&search=Order&offset=0&limit=25"
    )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["total"] == 1
    assert data["summary"] == {
        "total_assets": 7,
        "monitored_assets": 4,
        "assessed_assets": 4,
        "unassessed_assets": 3,
        "total_active_checks": 8,
        "green_assets": 2,
        "amber_assets": 1,
        "red_assets": 1,
        "unknown_assets": 3,
        "average_score": "82.50",
        "average_coverage": "76.25",
    }
    assert data["items"][0]["asset_record"]["description"] == "Order records"
    assert data["items"][0]["score"] == "96.00"
    assert data["items"][0]["rag_status"] == "green"
    assert data["items"][0]["coverage"] == "100.00"
    assert data["items"][0]["assessed_at"] == "2026-10-27T12:00:00"
    assert data["items"][0]["active_checks"] == 3
    assert data["items"][0]["evaluated_checks"] == 2

    summary_query = sql_of(inventory_session.execute.call_args_list[0].args[0])
    page_query = sql_of(inventory_session.execute.call_args_list[1].args[0])
    assert "asset.status IN ('active')" in summary_query
    assert "asset.asset_type_id IN (1)" in summary_query
    assert (
        'marketplace_search_key(asset.description COLLATE "C") COLLATE "C") LIKE'
        in summary_query
    )
    assert (
        'marketplace_search_key(data_quality_check.name COLLATE "C") COLLATE "C") LIKE'
        in summary_query
    )
    assert "CASE WHEN" in page_query
    assert "ORDER BY CASE WHEN" in page_query
    assert "rag_status, 'unknown') = 'green'" in page_query
    assert "JOIN asset_type" not in summary_query
    assert "JOIN source_system" not in summary_query
    assert "JOIN data_quality_assessment" not in summary_query
    inventory_session.commit.assert_not_called()
    inventory_session.flush.assert_not_called()


def test_anonymous_inventory_has_quality_without_connector_metadata(
    inventory_session,
) -> None:
    # The public landing page reuses quality scores but not the embedded source path.
    app.dependency_overrides[get_catalogue_reader] = lambda: None
    response = client.get("/api/public/data-quality/overview")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    item = response.json()["items"][0]
    assert item["score"] == "96.00"
    assert item["asset_record"]["external_qualified_name"] is None
    assert item["asset_record"]["metadata_json"] is None


@pytest.mark.parametrize("prefix", ["", "/api/public"])
def test_monitored_inventory_filters_before_pagination_without_changing_summary(
    inventory_session, prefix
) -> None:
    # Monitoring means active checks, including Assets without a known score.
    response = client.get(
        f"{prefix}/data-quality/overview?monitored_only=true&rag_status=unknown&limit=1"
    )
    assert response.status_code == 200, response.text
    queries = [
        sql_of(call.args[0]) for call in inventory_session.execute.call_args_list
    ]
    assert "total_checks, 0) > 0" not in queries[0]
    assert "total_checks, 0) > 0" in queries[1]
    assert "rag_status, 'unknown') = 'unknown'" in queries[1]
    count_queries = [
        sql_of(call.args[0]) for call in inventory_session.scalar.call_args_list
    ]
    assert any("total_checks, 0) > 0" in query for query in count_queries)
    assert response.json()["summary"]["monitored_assets"] == 4


def test_asset_inventory_search_also_matches_descriptions() -> None:
    from app.assets.service import asset_search_conditions

    conditions = asset_search_conditions(search="billing")

    assert any(
        'marketplace_search_key(asset.description COLLATE "C") COLLATE "C") LIKE'
        in str(condition.compile())
        for condition in conditions
    )


def test_asset_inventory_can_keep_search_limited_to_asset_fields(
    inventory_session,
) -> None:
    response = client.get(
        "/data-quality/overview?search=Order&search_check_names=false"
    )

    assert response.status_code == 200, response.text
    summary_query = sql_of(inventory_session.execute.call_args_list[0].args[0])
    assert (
        'marketplace_search_key(asset.description COLLATE "C") COLLATE "C") LIKE'
        in summary_query
    )
    assert (
        'marketplace_search_key(data_quality_check.name COLLATE "C") COLLATE "C") LIKE'
        not in summary_query
    )


def test_quality_trend_uses_latest_per_asset_and_reports_coverage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            current = datetime(2026, 1, 30, 12, 0)
            return current.replace(tzinfo=tz) if tz else current

    monkeypatch.setattr(service, "datetime", FixedDateTime)
    session = MagicMock()
    session.scalar.return_value = 2
    session.execute.side_effect = [
        Result(
            rows=[
                SimpleNamespace(
                    asset_id=1,
                    score=Decimal("80.00"),
                    rag_status="green",
                    assessed_at=datetime(2025, 12, 31, 14),
                )
            ]
        ),
        Result(
            rows=[
                SimpleNamespace(
                    asset_id=1,
                    score=Decimal("90.00"),
                    rag_status="green",
                    assessed_at=datetime(2026, 1, 15, 14),
                ),
                SimpleNamespace(
                    asset_id=2,
                    score=Decimal("100.00"),
                    rag_status="red",
                    assessed_at=datetime(2026, 1, 30, 10),
                ),
            ]
        ),
    ]

    trend = service.read_quality_trend(session)

    assert len(trend.points) == 30
    assert trend.points[0].average_score == Decimal("80.00")
    assert trend.points[0].assessed_assets == 1
    assert trend.points[0].coverage == Decimal("50.00")
    assert trend.points[14].average_score == Decimal("90.00")
    assert trend.points[14].assessed_assets == 1
    assert trend.points[-1].average_score == Decimal("95.00")
    assert trend.points[-1].assessed_assets == 2
    assert trend.points[-1].coverage == Decimal("100.00")
    assert "row_number() OVER" in sql_of(session.execute.call_args_list[0].args[0])


def test_quality_trend_returns_unknown_values_for_empty_asset_scope() -> None:
    session = MagicMock()
    session.scalar.return_value = 0

    trend = service.read_quality_trend(session)

    assert len(trend.points) == 30
    assert all(point.average_score is None for point in trend.points)
    assert all(point.total_assets == 0 for point in trend.points)
    assert session.execute.call_count == 0


def test_source_type_filters_apply_to_inventory_counts_and_rows(inventory_session):
    # Quality statistics and the Asset list must describe the same connector-filtered corpus.
    response = client.get(
        "/data-quality/overview?source_types=unity_catalog&source_types=mongodb"
    )
    assert response.status_code == 200
    statement = sql_of(inventory_session.execute.call_args_list[0].args[0])
    assert "source_system.source_type IN" in statement
    assert "unity_catalog" in statement and "databricks_unity_catalog" in statement
    assert "mongodb" in statement
