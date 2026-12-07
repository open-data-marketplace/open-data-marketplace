"""Provider implementation ownership must not move the shared Source contracts."""

from importlib import import_module
from pathlib import Path

import pytest

from app.core.database import model_registry
from app.core.database.base import Base
from app.source_systems.schemas import SourceSystemConnectionCreate
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.marketplace_catalog_model import MarketplaceCatalogAssignment
from app.unity_catalog.sync.staging_model import StagedDiscovery


def test_unity_models_remain_registered_on_the_shared_metadata():
    # Moving Python packages must neither duplicate tables nor omit them from Alembic discovery.
    for model in (MarketplaceCatalogAssignment, StagedDiscovery):
        assert getattr(model_registry, model.__name__) is model
        assert Base.metadata.tables[model.__tablename__] is model.__table__
        assert model.__module__.startswith("app.unity_catalog.")


def test_unity_options_and_provider_modules_have_one_canonical_home():
    # Source schemas compose the connector's options without retaining a second implementation.
    assert UnityCatalogConnectionOptions.__module__ == "app.unity_catalog.configuration"
    assert "UnityCatalogConnectionOptions" in str(
        SourceSystemConnectionCreate.model_fields["connection_options_json"].annotation
    )
    for name in (
        "connector",
        "sync.application",
        "sync.comparison",
        "sync.concurrency",
        "sync.finalization",
        "sync.identity_validation",
        "sync.readiness",
        "catalog_discovery",
        "marketplace_catalogs",
        "views",
    ):
        module = import_module(f"app.unity_catalog.{name}")
        assert module.__file__ is not None
        assert "/unity_catalog/" in str(Path(module.__file__).resolve())


def test_source_orchestration_remains_provider_neutral():
    # Queues, policy, schedules and the Source identity stay available to all connectors.
    for name in (
        "model",
        "queue_service",
        "schedule_service",
        "scan_service",
        "sync_service",
        "catalog_service",
        "catalog_editor_service",
    ):
        module = import_module(f"app.source_systems.{name}")
        assert module.__file__ is not None
        assert "/source_systems/" in str(Path(module.__file__).resolve())


def test_worker_can_import_unity_in_a_fresh_process():
    # Fresh child processes must resolve the same canonical modules as the API, without warm imports.
    import subprocess
    import sys

    code = """
from app.core.database import model_registry
from app.unity_catalog.connector import UnityCatalogMetadataConnector
from app.unity_catalog.sync import finalization as unity_finalization
from app.unity_catalog.sync.concurrency import dispatch_delay
from app.unity_catalog.views import unity_view_lifespan
assert callable(unity_finalization.coverage_unit)
assert dispatch_delay.get() is None
assert callable(unity_view_lifespan)
assert UnityCatalogMetadataConnector.connector_type
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("connector", ["mysql", "unity_catalog"])
def test_source_connection_revision_keys_stay_shared(connector):
    # Both SQL and REST sources must reject stale connection results through one neutral key.
    from app.source_systems.connection_identity import configuration_key
    from app.source_systems.model import SourceSystem, SourceSystemConnection
    from app.unity_catalog import catalog_discovery

    source = SourceSystem(code="provider", source_type=connector, is_active=True)
    connection = SourceSystemConnection(
        host="localhost",
        port=8081,
        username="reader",
        database_name="catalogue",
        ssl_mode="disabled",
        connection_options_json={},
        is_enabled=True,
        credential_version=1,
        encrypted_password="fixture-ciphertext",
    )
    key = configuration_key(source, connection)
    assert catalog_discovery.configuration_key is configuration_key
    assert configuration_key.__module__ == "app.source_systems.connection_identity"
    assert configuration_key(source, connection) == key
    connection.credential_version += 1
    assert configuration_key(source, connection) != key
