"""Real read-only SQL Server discovery persisted into a fixture-owned MySQL catalogue."""

import os
from collections import Counter
from uuid import uuid4

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import select

from app.assets.model import Asset, AssetRelationship
from app.source_systems.connection_service import upsert_source_connection
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystemConnection
from app.source_systems.operations_service import (
    test_source_draft_connection as check_edits,
)
from app.source_systems.schemas import SourceSystemConnectionCreate
from app.source_systems.sync_service import run_source_system_sync
from tests.conftest import isolated_catalogue
from tests.source_systems.test_scan_policy_mysql import pytestmark as mysql_only
from tests.source_systems.test_scan_policy_mysql import world as world

pytestmark = [
    mysql_only,
    pytest.mark.skipif(
        not os.getenv("SQLSERVER_E2E_PASSWORD"),
        reason="requires opt-in live SQL Server credentials",
    ),
]


@pytest.fixture(scope="module")
def mysql_catalogue():
    # Only a newly created, uniquely named MySQL test schema can be removed by this fixture.
    with isolated_catalogue("_mssql_" + uuid4().hex[:7] + "_test") as catalogue:
        yield catalogue


def test_live_metadata_repeat_credentials_human_metadata_and_migration(
    world, mysql_catalogue
):
    # The remote SQL Server demo is read-only; every Marketplace write stays in our disposable PostgreSQL schema.
    db, factory, actor, source, domains = world
    source.source_type = "sql_server"
    source.data_domain_id = domains[0].id
    db.commit()
    settings: dict[str, object] = dict(
        connector_type="sql_server",
        host=os.getenv("SQLSERVER_E2E_HOST", "127.0.0.1"),
        port=int(os.getenv("SQLSERVER_E2E_PORT", "1434")),
        database_name=os.getenv("SQLSERVER_E2E_DATABASE", "insurance_demo"),
        username=os.getenv("SQLSERVER_E2E_USER", "marketplace_reader"),
        ssl_mode=None,
        is_enabled=True,
        connection_options_json={
            "schemas": ["customer", "insurance"],
            "encrypt": True,
            "trust_server_certificate": True,
            "include_view_definitions": True,
        },
    )
    saved = upsert_source_connection(
        source.id,
        SourceSystemConnectionCreate.model_validate(
            {**settings, "password": SecretStr(os.environ["SQLSERVER_E2E_PASSWORD"])}
        ),
        db,
        actor,
    )
    stored = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    ciphertext = stored.encrypted_password
    version = stored.credential_version
    # A changed timeout can be tested with encrypted stored credentials without saving or returning the password.
    pending = SourceSystemConnectionCreate.model_validate(
        {
            **settings,
            "connection_options_json": {
                **{
                    "schemas": ["customer", "insurance"],
                    "encrypt": True,
                    "trust_server_certificate": True,
                    "include_view_definitions": True,
                },
                "query_timeout": 12,
            },
        }
    )
    assert check_edits(source.id, pending, db, actor).success
    unchanged = upsert_source_connection(
        source.id, SourceSystemConnectionCreate.model_validate(settings), db, actor
    )
    db.refresh(stored)
    assert (
        stored.encrypted_password == ciphertext
        and unchanged.credential_version == version == saved.credential_version
    )

    def scan():
        # Exercise the actual shared worker and default registered adapter, including leases and publication snapshots.
        run = enqueue_source_sync(source, db)
        db.commit()
        result = run_source_system_sync(run.id, session_factory=factory)
        assert result.status == "succeeded", result.error_message
        db.expire_all()
        return result

    first = scan()
    assets = list(db.scalars(select(Asset).where(Asset.source_system_id == source.id)))
    assert Counter(a.asset_type.code for a in assets) == {
        "database": 1,
        "schema": 2,
        "table": 3,
        "view": 1,
        "column": 26,
    }
    assert all(a.effective_data_domain_id == domains[0].id for a in assets)
    identities = {a.external_id: (a.id, a.external_qualified_name) for a in assets}
    relationships = list(
        db.scalars(
            select(AssetRelationship)
            .join(Asset, Asset.id == AssetRelationship.source_asset_id)
            .where(Asset.source_system_id == source.id)
        )
    )
    assert Counter(r.relationship_type.code for r in relationships) == {
        "contains": 32,
        "foreign_key": 2,
    }
    edges = {
        (r.relationship_type_id, r.source_asset_id, r.target_asset_id)
        for r in relationships
    }
    table = next(a for a in assets if a.name == "customers")
    assert table.description
    properties = table.metadata_json["_source_sync"]["properties"]
    assert [c["name"] for c in properties["primary_key"]["columns"]] == ["customer_id"]
    view = next(a for a in assets if a.asset_type.code == "view")
    assert view.metadata_json["_source_sync"]["properties"]["view_definition"]
    table.description = "Steward maintained description"
    table.display_name = "Steward display name"
    table.data_domain_id = domains[1].id
    table.status = "deprecated"
    db.commit()
    second = scan()
    assert second.assets_created == 0 and first.assets_created == 33
    refreshed = list(
        db.scalars(select(Asset).where(Asset.source_system_id == source.id))
    )
    assert identities == {
        a.external_id: (a.id, a.external_qualified_name) for a in refreshed
    }
    assert (
        table.description == "Steward maintained description"
        and table.display_name == "Steward display name"
    )
    assert table.data_domain_id == domains[1].id and table.status == "deprecated"
    repeated = list(
        db.scalars(
            select(AssetRelationship)
            .join(Asset, Asset.id == AssetRelationship.source_asset_id)
            .where(Asset.source_system_id == source.id)
        )
    )
    assert len(repeated) == len(edges) == 34
    assert {
        (r.relationship_type_id, r.source_asset_id, r.target_asset_id) for r in repeated
    } == edges
    # A downgrade cannot erase the structural key evidence just imported.
    _, config = mysql_catalogue
    with pytest.raises(RuntimeError, match="Cannot downgrade the baseline while"):
        command.downgrade(config, "base")
