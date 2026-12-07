"""Prove destructive schema fixtures refuse developer and unsupported databases."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tests import conftest


@pytest.mark.parametrize(
    ("dialect", "database"),
    [
        ("postgresql", "marketplace"),
        ("postgresql", "marketplace_v2"),
        ("postgresql", "marketplace_demo"),
        ("mysql", "marketplace_test"),
        ("sqlite", "marketplace_test"),
    ],
)
def test_schema_fixture_refuses_unsafe_database_before_connecting(
    monkeypatch, dialect, database
):
    # No opt-in environment variable can broaden the dedicated PostgreSQL *_test boundary.
    configured = MagicMock()
    configured.dialect = SimpleNamespace(name=dialect)
    configured.url = SimpleNamespace(database=database)
    monkeypatch.setattr(conftest, "engine", configured)
    monkeypatch.setenv("RUN_BASELINE_V2_TESTS", "1")
    with pytest.raises(pytest.fail.Exception, match="isolated PostgreSQL _test"):
        with conftest.isolated_catalogue("_migration_test"):
            pytest.fail("Unsafe schema creation was reached")
    configured.connect.assert_not_called()
