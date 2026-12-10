"""Separating Asset reads preserves existing application access and agent identities."""

import pytest
from alembic import command
from alembic.migration import MigrationContext
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.external_agents.model import ExternalAgent, ExternalApplication


def test_upgrade_preserves_existing_grants_without_enabling_new_apis(
    migration_catalogue,
):
    # Only this fixture-owned PostgreSQL schema is reversed; no application database is reset.
    engine, config = migration_catalogue
    command.downgrade(config, "pg_0005_reference_data")
    with Session(engine) as db, db.begin():
        application = ExternalApplication(
            name="Existing publisher",
            description="Legacy registration",
            permissions=[
                "data_product_get",
                "data_product_publish",
                "catalog_scan_submit",
            ],
            enabled=True,
        )
        agent = ExternalAgent(
            name="Existing agent",
            description="Agent",
            permissions=["data_product_get"],
            enabled=True,
        )
        db.add_all([application, agent])
    command.upgrade(config, "head")
    # The migration adds only the read authority that the existing API previously implied.
    with Session(engine) as db:
        application = db.scalars(select(ExternalApplication)).one()
        assert set(application.permissions) == {
            "data_product_get",
            "data_product_publish",
            "catalog_scan_submit",
            "asset_read",
        }
        assert db.scalars(select(ExternalAgent)).one().permissions == [
            "data_product_get"
        ]


@pytest.mark.parametrize(
    "retained_revision",
    ["pg_0008_canonical_tag_names", "pg_0006_application_permissions"],
)
def test_merge_upgrades_either_retained_history_without_replacing_applications(
    migration_catalogue, retained_revision: str
):
    # Each retained installation upgrades through its missing branch without rewriting an applied revision.
    engine, config = migration_catalogue
    command.downgrade(config, "base")
    command.upgrade(config, retained_revision)
    with Session(engine) as db, db.begin():
        application = ExternalApplication(
            name="Retained integration",
            description="Keep its selected authority",
            permissions=["catalog_scan_scope_read"],
            enabled=True,
        )
        db.add(application)
        db.flush()
        application_id = application.id
    command.upgrade(config, "head")

    # One shared ledger head exposes both features while preserving identity and selected grants.
    with engine.connect() as connection:
        assert MigrationContext.configure(connection).get_current_heads() == (
            "pg_0009_merge_application_access",
        )
        assert "data_format" in {
            column["name"] for column in inspect(connection).get_columns("data_product")
        }
    with Session(engine) as db:
        retained = db.get_one(ExternalApplication, application_id)
        assert retained.name == "Retained integration"
        assert retained.permissions == ["catalog_scan_scope_read"]
