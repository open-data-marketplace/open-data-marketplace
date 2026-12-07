import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import seed_logical_data_models


@pytest.fixture
def configured_seed_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    # Give the CLI a harmless configured database without opening a connection.
    monkeypatch.setattr(
        seed_logical_data_models,
        "engine",
        SimpleNamespace(url=SimpleNamespace(database="marketplace_test")),
    )
    monkeypatch.setattr(
        seed_logical_data_models, "application_environment", lambda: "DEVELOPMENT"
    )
    monkeypatch.setattr(
        seed_logical_data_models,
        "SessionLocal",
        Mock(side_effect=AssertionError("database session must not be opened")),
    )


def test_logical_seed_cli_requires_matching_database_confirmation(
    configured_seed_cli: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # An unconfirmed or differently acknowledged target must never reach the database.
    monkeypatch.setattr(
        sys, "argv", ["seed_logical_data_models", "--database-name", "other"]
    )
    with pytest.raises(SystemExit, match="must match DB_NAME"):
        seed_logical_data_models.main()

    monkeypatch.setattr(
        sys, "argv", ["seed_logical_data_models", "--database-name", "marketplace_test"]
    )
    with pytest.raises(SystemExit, match="Re-run with --confirm"):
        seed_logical_data_models.main()


def test_logical_seed_cli_refuses_production(
    configured_seed_cli: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Production protection takes precedence even when the target is acknowledged.
    monkeypatch.setattr(
        seed_logical_data_models, "application_environment", lambda: "PRODUCTION"
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "seed_logical_data_models",
            "--database-name",
            "marketplace_test",
            "--confirm",
        ],
    )
    with pytest.raises(SystemExit, match="cannot run in production"):
        seed_logical_data_models.main()
