"""Protect the application PostgreSQL connection configured at process startup."""

import certifi
import pytest

from app.core.config import database_url


@pytest.mark.parametrize("environment", [None, "DEVELOPMENT", "TEST"])
def test_nonproduction_leaves_libpq_tls_configuration_alone(monkeypatch, environment):
    # Local and test callers keep their existing libpq behavior.
    monkeypatch.delenv("ENV", raising=False)
    if environment is not None:
        monkeypatch.setenv("ENV", environment)
    monkeypatch.setenv("PGSSLMODE", "disable")
    monkeypatch.setenv("PGSSLROOTCERT", "unused-ca.pem")
    assert not database_url().query


@pytest.mark.parametrize("mode", [None, "", "require", "verify-ca", "disable"])
def test_production_requires_hostname_verification(monkeypatch, mode):
    # Encryption alone does not establish the identity of the production database.
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.delenv("PGSSLMODE", raising=False)
    if mode is not None:
        monkeypatch.setenv("PGSSLMODE", mode)
    with pytest.raises(RuntimeError, match="requires PGSSLMODE=verify-full"):
        database_url()


def test_production_pins_verified_tls_on_the_shared_url(monkeypatch):
    # Every consumer of the configured URL carries the same CA and TLS verification settings.
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv("PGSSLMODE", "verify-full")
    monkeypatch.setenv("PGSSLROOTCERT", certifi.where())
    monkeypatch.setenv("DB_HOST", "postgres.example")
    assert database_url().query == {
        "sslmode": "verify-full",
        "sslrootcert": certifi.where(),
        "gssencmode": "disable",
    }


def test_production_rejects_missing_relative_and_invalid_ca(monkeypatch, tmp_path):
    # Startup errors identify the setting without disclosing deployment paths.
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv("PGSSLMODE", "verify-full")
    monkeypatch.setenv("DB_HOST", "postgres.example")
    invalid = tmp_path / "synthetic-ca.pem"
    invalid.write_text("invalid certificate")
    for path in ("", "relative.pem", str(tmp_path / "missing.pem"), str(invalid)):
        monkeypatch.setenv("PGSSLROOTCERT", path)
        with pytest.raises(RuntimeError, match="requires PGSSLROOTCERT") as exc:
            database_url()
        assert str(tmp_path) not in str(exc.value)


@pytest.mark.parametrize(
    "host", ["/tmp", "@postgres", "postgres.example,/tmp", "postgres.example,"]
)
def test_production_rejects_socket_fallback(monkeypatch, host):
    # Unix sockets do not present a PostgreSQL TLS certificate.
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv("PGSSLMODE", "verify-full")
    monkeypatch.setenv("DB_HOST", host)
    with pytest.raises(RuntimeError, match="requires a TCP DB_HOST"):
        database_url()
