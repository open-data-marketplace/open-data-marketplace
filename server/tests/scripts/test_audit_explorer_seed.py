"""Verify that synthetic audit examples never bypass the demo seed safety checks."""

import sys
from unittest.mock import MagicMock

import pytest

from scripts import seed_audit_explorer as audit


@pytest.mark.parametrize(
    ("environment", "database_name", "confirm", "message"),
    [
        ("PRODUCTION", "marketplace", True, "cannot run in production"),
        ("DEVELOPMENT", "other", True, "must match DB_NAME"),
        ("DEVELOPMENT", "marketplace", False, "Re-run with --confirm"),
    ],
)
def test_cli_refuses_unsafe_targets(
    monkeypatch: pytest.MonkeyPatch,
    environment: str,
    database_name: str,
    confirm: bool,
    message: str,
) -> None:
    """Reject an unsafe invocation before opening a database session or checking migrations."""
    monkeypatch.setattr(audit, "application_environment", lambda: environment)
    engine = MagicMock()
    engine.url.database = "marketplace"
    monkeypatch.setattr(audit, "engine", engine)
    session = MagicMock()
    migration_check = MagicMock()
    monkeypatch.setattr(audit, "SessionLocal", session)
    monkeypatch.setattr(audit, "require_current_revision", migration_check)
    monkeypatch.setattr(
        sys,
        "argv",
        ["seed", "--database-name", database_name] + (["--confirm"] if confirm else []),
    )
    with pytest.raises(SystemExit, match=message):
        audit.main()
    session.assert_not_called()
    migration_check.assert_not_called()


def test_cli_runs_for_an_acknowledged_development_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Unlike the browser fixture, the demo phase supports ordinary application databases."""
    monkeypatch.setattr(audit, "application_environment", lambda: "DEVELOPMENT")
    engine = MagicMock()
    engine.url.database = "marketplace"
    monkeypatch.setattr(audit, "engine", engine)
    migration_check = MagicMock()
    session = MagicMock()
    seed = MagicMock(return_value=audit.SeedResult(created=32, preserved=0))
    monkeypatch.setattr(audit, "require_current_revision", migration_check)
    monkeypatch.setattr(audit, "SessionLocal", session)
    monkeypatch.setattr(audit, "seed", seed)
    monkeypatch.setattr(
        sys, "argv", ["seed", "--database-name", "marketplace", "--confirm"]
    )
    audit.main()
    migration_check.assert_called_once_with()
    seed.assert_called_once_with(session.return_value.__enter__.return_value)
    assert "32 created, 0 preserved" in capsys.readouterr().out
