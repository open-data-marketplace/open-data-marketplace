"""Verify bounded Asset quality reads retain persisted evidence and public contracts."""

from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from app.data_quality import service


def test_missing_result_filter_uses_outer_join_and_description_search() -> None:
    db = MagicMock()
    db.scalar.return_value = 0
    db.execute.return_value.all.return_value = []
    db.execute.return_value.unique.return_value.all.return_value = []
    db.scalars.return_value = []
    page = service.list_checks(
        db,
        asset_id=5,
        status="active",
        latest_outcome="not_evaluated",
        search="identifier",
        offset=10,
        limit=10,
    )
    statement = str(db.execute.call_args.args[0].compile(dialect=postgresql.dialect()))
    assert "LEFT OUTER JOIN data_quality_result" in statement
    assert "data_quality_result.id IS NULL" in statement
    assert "data_quality_result.current_check_id = data_quality_check.id" in statement
    assert (
        'marketplace_search_key(data_quality_check.description COLLATE "C") COLLATE "C") LIKE'
        in statement
    )
    assert (
        'marketplace_search_key(data_quality_check.name COLLATE "C") COLLATE "C") LIKE'
        in statement
    )
    assert "LIMIT" in statement
    assert page.total == 0


@pytest.mark.parametrize("days", [30, 90])
def test_asset_trend_retains_daily_effective_policy_status_and_coverage(
    monkeypatch: pytest.MonkeyPatch,
    days: int,
) -> None:
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 10, 28, 12, 0, tzinfo=tz)

    monkeypatch.setattr(service, "datetime", FixedDateTime)
    monkeypatch.setattr(service, "_daily_outcomes", lambda *_args: [])
    asset_reader = MagicMock()
    monkeypatch.setattr(service, "_read_asset", asset_reader)
    db = MagicMock()
    db.scalar.return_value = 1
    db.execute.side_effect = [
        [],
        [
            SimpleNamespace(
                asset_id=5,
                score=Decimal("98"),
                rag_status="green",
                coverage=Decimal("100"),
                assessed_at=datetime(2026, 10, 26, 10),
            ),
            SimpleNamespace(
                asset_id=5,
                score=Decimal("98"),
                rag_status="red",
                coverage=Decimal("80"),
                assessed_at=datetime(2026, 10, 26, 15),
            ),
            SimpleNamespace(
                asset_id=5,
                score=None,
                rag_status="unknown",
                coverage=Decimal("0"),
                assessed_at=datetime(2026, 10, 28, 12),
            ),
        ],
    ]
    trend = service.read_quality_trend(db, asset_id=5, days=days)
    assert len(trend.points) == days
    assert trend.points[0].average_score is None
    assert trend.points[0].assessed_at is None
    assert trend.points[-3].average_score == Decimal("98")
    assert trend.points[-3].rag_status == "red"
    assert trend.points[-3].coverage == Decimal("80")
    assert trend.points[-2].assessed_at == datetime(2026, 10, 26, 15)
    assert trend.points[-1].average_score is None
    assert trend.points[-1].rag_status == "unknown"
    assert trend.points[-1].coverage == Decimal("0")
    assert trend.points[-1].assessed_at == datetime(2026, 10, 28, 12)
    asset_sql = str(db.scalar.call_args.args[0].compile(dialect=postgresql.dialect()))
    assert "asset.id =" in asset_sql
    asset_reader.assert_called_once_with(5, db)
