"""Exercise the configured stdout sink without altering pytest's logging state."""

import json
import logging
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from tests.core.logging_test_helpers import production_tls_environment


def _run_script(
    source: str, *, environment: str = "PRODUCTION", level: str = "INFO"
) -> subprocess.CompletedProcess[str]:
    # Isolate the production logger setup and capture the exact output delivered to collectors.
    result = subprocess.run(
        [sys.executable, "-c", source],
        cwd=Path(__file__).resolve().parents[2],
        env={
            **os.environ,
            "ENV": environment,
            "LOG_LEVEL": level,
            **production_tls_environment(),
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result


# Emit recognizable application, server and dependency messages with synthetic sensitive values.
_SAMPLE = """
import logging
import structlog
from sqlalchemy.exc import OperationalError
from app.core.logging import configure_logging

configure_logging()
configure_logging()
log = structlog.get_logger("app.example")
log.info("application.started", component="api", authorization="private-header")
logging.getLogger("app.source_systems.operations_service").info("Connection test failed")
logging.getLogger("uvicorn.error").info("Application startup complete.")
logging.getLogger("uvicorn.error").error("Unreviewed server failure %s", "private-server")
access = logging.getLogger("uvicorn.access")
access.info('%s - "%s %s HTTP/%s" %d', 'private-client', 'GET', '/private-path?q=private-query', '1.1', 200)
access.info('private-client - "POST /private-path?token=private-query HTTP/1.1" 204')
access.info('%s - "%s %s HTTP/%s" %d', 'private-client', 'GET', '/auth/oidc/callback?code=private-oidc', '1.1', 303)
logging.getLogger("httpx").info('HTTP Request: %s %s "%s %d %s"', 'GET', 'https://user:private-http@example.test/path', 'HTTP/1.1', 429, 'private-reason')
logging.getLogger("third.party").warning("Password: %s", "private-argument")
logging.getLogger("third.party").error("postgresql://user:private-dsn@host/database")
logging.getLogger("app.example").info("A request body %s", "private-body")

def connect():
    raise OperationalError("SELECT private-sql", {"token": "private-bind"}, ValueError("private-db"))

try:
    try:
        connect()
    except OperationalError as failure:
        raise RuntimeError("private-runtime") from failure
except RuntimeError:
    logging.getLogger("app.example").exception("Private message %s", "private-message", stack_info=True)
    log.exception("application.failed", component="private-component", body="private-input")
"""


@pytest.mark.parametrize("environment", ["PRODUCTION", "DEVELOPMENT"])
def test_rendered_output_has_diagnostics_and_excludes_secrets(environment):
    # Stdlib and structlog use the same redaction, including cause chains and Uvicorn request targets.
    result = _run_script(_SAMPLE, environment=environment)
    assert "private-" not in result.stdout + result.stderr
    assert not result.stderr
    assert result.stdout.count("application.started") == 1
    assert result.stdout.count("server.startup_completed") == 1
    assert result.stdout.count("server.diagnostic") == 1
    assert result.stdout.count("OperationalError") == 2
    assert "Connection test failed" in result.stdout
    assert "http_client.response" in result.stdout
    if environment == "DEVELOPMENT":
        assert "[info" in result.stdout
        assert "[app.example]" in result.stdout
        assert "component=api" in result.stdout
        assert result.stdout.count("server.access") == 3
        return

    rows = [json.loads(line) for line in result.stdout.splitlines()]
    for row in rows:
        assert datetime.fromisoformat(row["timestamp"]).utcoffset() == timedelta(0)
        assert {"level", "logger", "event"} <= row.keys()
    started = next(row for row in rows if row["event"] == "application.started")
    assert started["logger"] == "app.example" and started["level"] == "info"
    assert started["component"] == "api"
    assert [
        (row["method"], row["status"])
        for row in rows
        if row["event"] == "server.access"
    ] == [("GET", 200), ("POST", 204)]
    exceptions = [row["exception_chain"] for row in rows if "exception_chain" in row]
    assert len(exceptions) == 2
    for chain in exceptions:
        assert [(entry["type"], entry["relationship"]) for entry in chain] == [
            ("RuntimeError", "raised"),
            ("OperationalError", "cause"),
        ]
        assert chain[1]["frames"][-1]["function"] == "connect"
        assert set(chain[1]["frames"][-1]) == {"file", "line", "function"}


def test_levels_can_enable_marketplace_debug_without_third_party_debug():
    # Explicit logger overrides can still enable diagnostics for a specific dependency.
    source = """
import logging
import structlog
from app.core.logging import configure_logging

configure_logging()
structlog.get_logger("app.example").debug("application.debug")
logging.getLogger("app.example").debug("event=legacy_debug")
logging.getLogger("httpx").debug("Client trace")
logging.getLogger("diagnostic.third_party").setLevel(logging.DEBUG)
logging.getLogger("diagnostic.third_party").debug("Client trace")
"""
    defaults = _run_script(source)
    assert "application.debug" not in defaults.stdout
    assert "legacy_debug" not in defaults.stdout
    debug = _run_script(source, level=" debug ")
    assert "application.debug" in debug.stdout
    assert "legacy_debug" in debug.stdout
    assert "diagnostic.third_party" in debug.stdout
    assert "httpx" not in debug.stdout


def test_invalid_level_fails_without_echoing_operator_input(monkeypatch):
    # Validate the level through the same settings accessor used during startup.
    from app.core.config import application_log_level

    monkeypatch.setenv("LOG_LEVEL", "   ")
    assert application_log_level() == "INFO"
    monkeypatch.setenv("LOG_LEVEL", "private-invalid-level")
    with pytest.raises(RuntimeError, match=r"^Invalid LOG_LEVEL: expected") as error:
        application_log_level()
    assert "private-invalid-level" not in str(error.value)


def test_formatting_failure_reports_only_fixed_diagnostic():
    # StreamHandler's standard fallback would disclose the original log record on stderr.
    result = _run_script(
        """
import logging
from app.core.logging import configure_logging

class BadMessage:
    def __str__(self):
        raise RuntimeError("private-formatting-error")
    def __repr__(self):
        return "private-object"

configure_logging()
logging.getLogger("third.party").error(BadMessage(), "private-positional-arg")
logging.getLogger("uvicorn.error").info("Application startup complete.")
"""
    )
    assert result.stderr == "Marketplace logging could not emit a record.\n"
    assert "server.startup_completed" in result.stdout
    assert "private-" not in result.stdout


def test_configuration_keeps_existing_capture_handler(caplog, monkeypatch):
    # Preserve pytest's record capture while the Marketplace handler renders independently.
    from app.core.logging import configure_logging

    monkeypatch.setenv("ENV", "DEVELOPMENT")
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    with caplog.at_level(logging.INFO):
        configure_logging()
        configure_logging()
        logging.getLogger("app.example").info("event=capture_still_works")
    assert (
        sum(record.msg == "event=capture_still_works" for record in caplog.records) == 1
    )


@pytest.mark.parametrize("environment", ["PRODUCTION", "DEVELOPMENT"])
def test_actual_scan_producer_output_round_trips_into_benchmark(environment, tmp_path):
    # Feed both existing producers through the same sink used by the worker entrypoint.
    from app.source_systems.benchmark_telemetry import capture_logs

    result = _run_script(
        """
from app.core.logging import configure_logging
from app.source_systems.telemetry import measure_scan

configure_logging()
with measure_scan(71) as measurement:
    measurement.database["queries"] = 3
""",
        environment=environment,
    )
    path = tmp_path / "worker.log"
    legacy = {"run_id": 71, "database": {"commits": 1}, "secret": "private-extra"}
    path.write_text(result.stdout + "event=scan_telemetry " + json.dumps(legacy) + "\n")
    report = capture_logs(
        [path],
        71,
        "2026-01-01T00:00:00+00:00",
        "2027-01-01T00:00:00+00:00",
        tmp_path / "evidence.jsonl",
    )
    assert report["records"] == 2
    assert report["run_roles"]["unattributed_legacy"]["database"]["commits"] == 1
    assert "private-extra" not in (tmp_path / "evidence.jsonl").read_text()
    assert report["run_roles"]["scanner"]["database"]["queries"] == 3
    activity = json.loads((tmp_path / "evidence.activity.json").read_text())
    assert len(activity["chunks"]) == 2
    assert activity["chunks"][-1]["terminal"] is True


def test_native_uvicorn_import_configures_logging_with_lifespan_disabled():
    # A serving child keeps safe server diagnostics and disables its redundant access sink.
    result = _run_script(
        """
import logging
import os
import uvicorn

os.environ["MCP_ALLOWED_HOSTS"] = '["localhost"]'
os.environ["MCP_ALLOWED_ORIGINS"] = '["http://localhost"]'
uvicorn.Config("app.main:app", lifespan="off").load()
access = logging.getLogger("uvicorn.access")
assert not access.hasHandlers()
access.info('%s - "%s %s HTTP/%s" %d', 'private-client', 'GET', '/private-path', '1.1', 200)
access.info('%s - "%s %s HTTP/%s" %d', 'private-client', 'GET', '/auth/oidc/callback?code=private-code', '1.1', 303)
logging.getLogger("uvicorn.error").error("Invalid HTTP request received.")
"""
    )
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    assert [(row["event"], row.get("status")) for row in rows] == [
        ("server.invalid_http_request", None),
    ]
    assert "private-" not in result.stdout + result.stderr


def test_uvicorn_startup_failure_retains_safe_lifespan_frames():
    # A failed lifespan never binds a socket. Use actual Uvicorn/Starlette propagation before bind.
    result = _run_script(
        """
import asyncio
import os
import uvicorn

os.environ["MCP_ALLOWED_HOSTS"] = '["localhost"]'
os.environ["MCP_ALLOWED_ORIGINS"] = '["http://localhost"]'
config = uvicorn.Config("app.main:app", lifespan="on")
config.load()
from app import main

def fail_before_services():
    raise RuntimeError("private-startup-value")

main.initialize_outbound_tls = fail_before_services
server = uvicorn.Server(config)
try:
    asyncio.run(server.serve())
except SystemExit as error:
    assert error.code == 3
assert not server.started
"""
    )
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    failures = [row for row in rows if row["event"] == "application.lifespan_failed"]
    assert len(failures) == 1
    assert failures[0]["exception_chain"][0]["type"] == "RuntimeError"
    assert (
        failures[0]["exception_chain"][0]["frames"][-1]["function"]
        == "fail_before_services"
    )
    assert sum("exception_chain" in row for row in rows) == 1
    assert any(row["event"] == "server.startup_failed" for row in rows)
    assert "private-startup-value" not in result.stdout + result.stderr


def test_local_storage_copies_sanitized_stdout(monkeypatch, tmp_path):
    # Persistence receives exactly the safe console records once, even after reconfiguration.
    monkeypatch.setenv("LOGGING_STORAGE", "local")
    monkeypatch.setenv("LOGGING_DIRECTORY", str(tmp_path))
    result = _run_script(_SAMPLE)

    (path,) = tmp_path.glob("*.log")
    assert path.read_text() == result.stdout
    assert path.stat().st_mode & 0o777 == 0o600
    assert "private-" not in path.read_text()


def test_azure_storage_writes_records_to_default_container(monkeypatch):
    # Stub the account so the production handler can exercise asynchronous Azure delivery.
    monkeypatch.setenv("LOGGING_STORAGE", "azure")
    monkeypatch.setenv(
        "LOGGING_AZURE_ACCOUNT_URL", "https://example.blob.core.windows.net"
    )
    monkeypatch.delenv("LOGGING_AZURE_CONTAINER", raising=False)
    result = _run_script(
        """
import atexit
from unittest.mock import MagicMock, patch
import structlog
from app.core.logging import configure_logging

client = MagicMock()
service = MagicMock()
service.__enter__.return_value = client

def verify():
    client.get_container_client.assert_called_once_with("logging")
    upload = client.get_container_client.return_value.upload_blob
    upload.assert_called_once()
    name, content = upload.call_args.args
    assert name.endswith(".log")
    assert upload.call_args.kwargs == {"overwrite": False}
    assert b"application.started" in content
    assert b"private-header" not in content
    print("upload verified")

atexit.register(verify)
with patch("app.core.log_storage.DefaultAzureCredential"), patch(
    "app.core.log_storage.BlobServiceClient", return_value=service
):
    configure_logging()
    structlog.get_logger("app.example").info(
        "application.started", authorization="private-header"
    )
    from logging import getLogger
    from app.core.logging import _SafeStreamHandler
    handler = next(h for h in getLogger().handlers if isinstance(h, _SafeStreamHandler))
    atexit.unregister(handler.storage._shutdown)
    handler.storage._shutdown()
"""
    )
    assert "upload verified" in result.stdout
    assert not result.stderr
