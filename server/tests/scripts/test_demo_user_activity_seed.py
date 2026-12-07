"""Exercise the activity plan and development-only CLI without writing a database."""

import sys
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from scripts import seed_demo_user_activity as activity
from scripts.seed_reference_data import DOMAINS, username


@pytest.mark.parametrize("year", [2026, 2027, 2036])
def test_plan_has_recent_inactive_and_disabled_demo_users(year: int) -> None:
    """Keep most demo users recent, including when the seed runs years in the future."""
    now = datetime(year, 10, 28, 12, 0, tzinfo=UTC)
    plan = activity.build_plan(now)
    cutoff = now.replace(tzinfo=None) - timedelta(days=30)

    assert len(plan) == len({item.username for item in plan}) == 6 * len(DOMAINS)
    assert {item.username for item in plan} == {
        username(domain, position)
        for domain in DOMAINS
        for position in range(len(domain.people))
    }
    assert sum(
        not item.is_disabled and item.last_login_at >= cutoff for item in plan
    ) == 4 * len(DOMAINS)
    assert sum(
        not item.is_disabled and item.last_login_at < cutoff for item in plan
    ) == len(DOMAINS)
    assert sum(item.is_disabled for item in plan) == len(DOMAINS)
    assert all(item.last_login_at < now.replace(tzinfo=None) for item in plan)
    assert all(item.last_login_at.tzinfo is None for item in plan)
    assert all(not plan[index].is_disabled for index in range(0, len(plan), 6))
    assert min(item.last_login_at for item in plan) == now.replace(
        tzinfo=None
    ) - timedelta(days=45 + (len(DOMAINS) - 1) * 9)


def test_plan_rebases_dates_and_normalizes_utc() -> None:
    """Changing run time shifts dates, not the people selected for each status."""
    now = datetime(2026, 10, 28, 15, 0, tzinfo=timezone(timedelta(hours=2)))
    first = activity.build_plan(now)
    later = activity.build_plan(now + timedelta(days=365))
    assert first == activity.build_plan(now.astimezone(UTC))
    assert first[0].last_login_at == datetime(2026, 10, 28, 11)
    for before, after in zip(first, later, strict=True):
        assert before.username == after.username
        assert before.is_disabled == after.is_disabled
        assert after.last_login_at - before.last_login_at == timedelta(days=365)


def test_naive_reference_time_is_rejected() -> None:
    """Avoid interpreting a local machine's wall clock as UTC by accident."""
    with pytest.raises(ValueError, match="timezone-aware"):
        activity.build_plan(datetime(2026, 10, 28))


def test_missing_prerequisites_do_not_create_users() -> None:
    """This overlay must not replace the base reference seed or create identities."""
    db = MagicMock()
    db.scalars.return_value = []
    with pytest.raises(RuntimeError, match="run scripts.seed_reference_data first"):
        activity.seed(db)
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    ("environment", "database_name", "confirm", "message"),
    [
        ("PRODUCTION", "marketplace", True, "cannot run in production"),
        ("DEVELOPMENT", "other", True, "must match DB_NAME"),
        ("DEVELOPMENT", "marketplace", False, "Re-run with --confirm"),
    ],
)
def test_cli_refuses_unacknowledged_or_production_database(
    monkeypatch: pytest.MonkeyPatch,
    environment: str,
    database_name: str,
    confirm: bool,
    message: str,
) -> None:
    """Reject unsafe invocations before a database session can be opened."""
    monkeypatch.setattr(activity, "application_environment", lambda: environment)
    mock_engine = MagicMock()
    mock_engine.url.database = "marketplace"
    monkeypatch.setattr(activity, "engine", mock_engine)
    session = MagicMock()
    monkeypatch.setattr(activity, "SessionLocal", session)
    monkeypatch.setattr(
        sys,
        "argv",
        ["seed", "--database-name", database_name] + (["--confirm"] if confirm else []),
    )
    with pytest.raises(SystemExit, match=message):
        activity.main()
    session.assert_not_called()
