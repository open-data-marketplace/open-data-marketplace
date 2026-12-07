"""Application database limits fail closed without requiring a running database."""

from socket import AF_INET, SOCK_STREAM, socket
from threading import Event, Thread
from time import monotonic
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError
from sqlalchemy import URL
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import QueuePool

from app.core.config import DatabaseSettings, database_settings
from app.core.database import session
from app.core.database.session import application_engine


@pytest.mark.parametrize("field", list(DatabaseSettings.model_fields))
@pytest.mark.parametrize("value", ["0", "-1", "nan", "None", "1.5", "300001"])
def test_invalid_database_budgets_are_rejected(monkeypatch, field, value):
    # Typos and unlimited connector values cannot silently remove a production safety limit.
    monkeypatch.setenv("DB_" + field.upper(), value)
    if field == "max_overflow" and value == "0":
        # Zero overflow deliberately caps connections at the configured pool size.
        assert database_settings().max_overflow == 0
        return
    with pytest.raises(RuntimeError, match="Invalid DB timeout configuration"):
        database_settings()


def test_server_budgets_precede_read_deadline():
    # Prefer SQL rollback semantics to a severed transport when the server can interrupt the work.
    for values in [dict(select_timeout_ms=10000), dict(lock_timeout_seconds=10)]:
        with pytest.raises(ValidationError):
            DatabaseSettings(**values)


def test_environment_database_budget_overrides(monkeypatch):
    # Deployment-specific tuning goes through the same validation used by engine construction.
    monkeypatch.setenv("DB_READ_TIMEOUT_SECONDS", "20")
    monkeypatch.setenv("DB_SELECT_TIMEOUT_MS", "8000")
    settings = database_settings()
    assert settings.read_timeout_seconds == 20
    assert settings.select_timeout_ms == 8000


def test_postgresql_connection_and_server_budgets_are_finite(monkeypatch):
    # libpq has no per-read/write deadlines: server and transport budgets must both be explicit.
    create = MagicMock()
    monkeypatch.setattr(session, "create_engine", create)
    application_engine(URL.create("postgresql+psycopg"), DatabaseSettings())
    arguments = create.call_args.kwargs["connect_args"]
    assert arguments["connect_timeout"] == 5
    assert arguments["tcp_user_timeout"] == 10_000
    assert arguments["keepalives"] == 1
    assert arguments["keepalives_count"] == 1
    options = arguments["options"]
    assert "statement_timeout=5000" in options
    assert "lock_timeout=3000" in options
    assert "idle_in_transaction_session_timeout" not in options
    assert "timezone=UTC" in options


def test_fixture_search_path_survives_authoritative_deadline_options(monkeypatch):
    # Worker subprocesses must retain their isolated schema without overriding application safety budgets.
    create = MagicMock()
    monkeypatch.setattr(session, "create_engine", create)
    monkeypatch.setenv(
        "PGOPTIONS",
        "-csearch_path=marketplace_fixture_test,public -cstatement_timeout=0",
    )
    application_engine(URL.create("postgresql+psycopg"), DatabaseSettings())
    options = create.call_args.kwargs["connect_args"]["options"]
    assert "-csearch_path=marketplace_fixture_test,public" in options
    assert options.index("statement_timeout=0") < options.index(
        "statement_timeout=5000"
    )


def test_url_search_path_takes_precedence_and_retains_authoritative_budgets(
    monkeypatch,
):
    # In-process fixture engines carry their schema in the URL rather than a subprocess environment.
    create = MagicMock()
    monkeypatch.setattr(session, "create_engine", create)
    monkeypatch.setenv("PGOPTIONS", "-csearch_path=unrelated,public")
    url = URL.create(
        "postgresql+psycopg",
        query={
            "options": "-csearch_path=marketplace_fixture_test,public -cstatement_timeout=0"
        },
    )
    application_engine(url, DatabaseSettings())
    options = create.call_args.kwargs["connect_args"]["options"]
    assert "-csearch_path=marketplace_fixture_test,public" in options
    assert "unrelated" not in options
    assert options.index("statement_timeout=0") < options.index(
        "statement_timeout=5000"
    )
    assert "lock_timeout=3000" in options
    assert "timezone=UTC" in options


def test_repeated_url_options_are_rejected_before_connection_creation(monkeypatch):
    # Ambiguous libpq options cannot silently drop the fixture's schema boundary.
    create = MagicMock()
    monkeypatch.setattr(session, "create_engine", create)
    url = URL.create(
        "postgresql+psycopg",
        query={"options": ("-csearch_path=first", "-csearch_path=second")},
    )
    with pytest.raises(ValueError, match="options must be supplied once"):
        application_engine(url, DatabaseSettings())
    create.assert_not_called()


def test_silent_postgresql_handshake_is_bounded():
    # Accept TCP but never complete PostgreSQL negotiation; libpq must end the connection attempt.
    stop, accepted = Event(), Event()
    with socket(AF_INET, SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(3)

        def stall():
            # Keep the accepted peer alive until the client's timeout has actually fired.
            peer, _ = listener.accept()
            with peer:
                accepted.set()
                stop.wait(5)

        thread = Thread(target=stall)
        thread.start()
        configured = application_engine(
            URL.create(
                "postgresql+psycopg",
                host="127.0.0.1",
                port=listener.getsockname()[1],
            ),
            DatabaseSettings(connect_timeout_seconds=1),
        )
        start = monotonic()
        try:
            with pytest.raises(DBAPIError):
                configured.connect()
            assert accepted.is_set()
            assert 0.5 <= monotonic() - start < 4
            assert isinstance(configured.pool, QueuePool)
            assert configured.pool.checkedout() == 0
        finally:
            stop.set()
            thread.join(5)
            configured.dispose()
        assert not thread.is_alive()
