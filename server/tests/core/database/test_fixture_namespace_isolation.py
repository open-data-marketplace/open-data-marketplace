"""Disposable migration catalogues must never inherit retained stress-test tables."""

from sqlalchemy import text


def test_migration_catalogue_has_no_public_fallback(migration_catalogue):
    # A reversed fixture cannot resolve an identically named table in the retained public inventory.
    engine, config = migration_catalogue
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT current_schemas(false)")) == [
            config.attributes["fixture_schema"]
        ]
