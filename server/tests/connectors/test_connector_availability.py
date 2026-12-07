"""Source setup advertises installed drivers without hiding unrelated failures."""

import sys
from types import ModuleType
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.connectors import registry
from app.connectors.errors import ConnectorConfigurationError
from app.connectors.sql_server.configuration import DRIVER
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.users.model import User


@pytest.fixture(autouse=True)
def isolated_driver_warnings(monkeypatch):
    # Each test represents a fresh backend process, independent of earlier capability probes.
    monkeypatch.setattr(registry, "_driver_warning_states", set())


def test_missing_import_warns_once_without_tracebacks_and_detects_recovery(
    monkeypatch, caplog
):
    # Repeated setup/import checks must stay quiet while a repaired dependency becomes usable immediately.
    calls = 0
    repaired = False

    def optional_import(_name):
        nonlocal calls
        calls += 1
        if not repaired:
            raise ImportError("native library details must not flood logs")

    monkeypatch.setattr(registry, "import_module", optional_import)
    for _ in range(1000):
        assert not registry._driver_available("pyodbc")
    assert calls == 1000
    assert len(caplog.records) == 1
    assert caplog.records[0].exc_info is None
    assert "native library details" not in caplog.text
    repaired = True
    assert registry._driver_available("pyodbc")
    repaired = False
    assert not registry._driver_available("pyodbc")
    assert len(caplog.records) == 2


@pytest.mark.parametrize("enumeration_error", [False, True])
def test_native_driver_outage_warns_once_until_recovery(
    monkeypatch, caplog, enumeration_error
):
    # A successful binding import must not reset warnings for a still-missing or unreadable native driver.
    class ODBCError(Exception):
        pass

    repaired = False

    def drivers():
        if enumeration_error and not repaired:
            raise ODBCError("private driver configuration details")
        return [DRIVER] if repaired else []

    binding = ModuleType("pyodbc")
    monkeypatch.setattr(binding, "drivers", drivers, raising=False)
    monkeypatch.setattr(binding, "Error", ODBCError, raising=False)
    monkeypatch.setitem(sys.modules, "pyodbc", binding)
    for _ in range(1000):
        assert not registry._sql_server_available()
    assert len(caplog.records) == 1
    assert caplog.records[0].exc_info is None
    repaired = True
    assert registry._sql_server_available()
    repaired = False
    assert not registry._sql_server_available()
    assert len(caplog.records) == 2


@pytest.mark.parametrize(
    ("module_name", "hidden"),
    [
        ("mysql.connector", {"mysql", "mariadb"}),
        ("httpx", {"unity_catalog", "databricks_sql_warehouse"}),
        ("httpx2", {"soda"}),
        ("psycopg", {"postgresql"}),
        ("pyodbc", {"sql_server", "odbc"}),
        ("oracledb", {"oracle"}),
        ("duckdb", {"duckdb"}),
        ("pymongo", {"mongodb"}),
    ],
)
@pytest.mark.parametrize("error_type", [ModuleNotFoundError, ImportError])
def test_missing_driver_removes_only_its_connectors(
    monkeypatch, caplog, module_name, hidden, error_type
):
    # Python packages and their native libraries are independently optional for source setup.
    installed = registry.create_default_registry()
    before = set(installed.registered_types())
    profiles_before = {profile.code for profile in installed.configurations()}
    original_import = registry.import_module

    def available_driver(name):
        if name == module_name:
            raise error_type("driver unavailable")
        return original_import(name)

    monkeypatch.setattr(registry, "import_module", available_driver)
    available = registry.create_default_registry()
    assert set(available.registered_types()) == before - hidden
    # Internal factories can exist without a Source system setup profile.
    assert {
        profile.code for profile in available.configurations()
    } == profiles_before - hidden
    assert f"module={module_name}" in caplog.text
    for code in hidden:
        assert available.configuration(code) is None
        with pytest.raises(ConnectorConfigurationError):
            available.create(code)


@pytest.mark.parametrize(
    ("drivers", "available"),
    [([], False), (["ODBC Driver 17 for SQL Server"], False), ([DRIVER], True)],
)
def test_sql_server_requires_the_supported_native_driver(
    monkeypatch, caplog, drivers, available
):
    # A loadable Python binding cannot advertise SQL Server without the native Driver 18.
    binding = ModuleType("pyodbc")
    monkeypatch.setattr(binding, "drivers", lambda: drivers, raising=False)
    monkeypatch.setitem(sys.modules, "pyodbc", binding)
    assert registry._sql_server_available() is available
    if not available:
        assert DRIVER in caplog.text


def test_unexpected_driver_failures_are_not_treated_as_missing(monkeypatch):
    # Only import failures mean an unavailable dependency; programming errors must remain visible.
    def broken_driver(_name):
        raise RuntimeError("unexpected driver failure")

    monkeypatch.setattr(registry, "import_module", broken_driver)
    with pytest.raises(RuntimeError, match="unexpected driver failure"):
        registry.create_default_registry()


def test_unreadable_odbc_driver_configuration_hides_sql_server(monkeypatch, caplog):
    # A broken local ODBC configuration must not block other source-system setup choices.
    class ODBCError(Exception):
        pass

    def unreadable_drivers():
        raise ODBCError("ODBC driver configuration unavailable")

    binding = ModuleType("pyodbc")
    monkeypatch.setattr(binding, "drivers", unreadable_drivers, raising=False)
    monkeypatch.setattr(binding, "Error", ODBCError, raising=False)
    monkeypatch.setitem(sys.modules, "pyodbc", binding)
    assert not registry._sql_server_available()
    assert "reason=driver_enumeration_failed" in caplog.text


def test_options_endpoint_survives_missing_drivers_and_retains_historical_labels(
    monkeypatch,
):
    # The existing API contract supplies only installed setup profiles while preserving catalogue labels.
    original_import = registry.import_module

    def installed_drivers(name):
        if name not in {"mysql.connector", "httpx"}:
            raise ImportError("native driver library unavailable")
        return original_import(name)

    monkeypatch.setattr(registry, "import_module", installed_drivers)
    db = MagicMock(spec=Session)
    db.scalars.return_value.all.side_effect = [
        ["sql_server", "legacy_platform"],
        ["development"],
        [],
    ]
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    monkeypatch.setitem(
        app.dependency_overrides,
        get_current_user,
        lambda: User(id=1, username="source-options-reader", role="guest"),
    )
    response = TestClient(app).get("/source-systems/filter-options")
    assert response.status_code == 200
    options = response.json()
    assert {profile["code"] for profile in options["connector_configurations"]} == {
        "mysql",
        "mariadb",
        "unity_catalog",
    }
    assert {"sql_server", "legacy_platform"} <= {
        source["code"] for source in options["source_types"]
    }
    assert options["environments"] == ["development"]


def test_options_endpoint_still_requires_sign_in():
    # Driver availability must not expand access to authenticated source-management metadata.
    response = TestClient(app).get("/source-systems/filter-options")
    assert response.status_code == 401
