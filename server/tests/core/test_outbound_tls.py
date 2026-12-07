"""Outbound API TLS is a deployment policy, independent of provider and hostname."""

import asyncio
import logging
import ssl
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import MagicMock, patch

import certifi
import httpx2
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from openai import APIConnectionError
from pydantic import HttpUrl, SecretStr, ValidationError

from app import main
from app.agent import providers
from app.agent.settings import AgentSettings
from app.connectors.egress import SourceDestinationDenied
from app.connectors.errors import ConnectorConnectionError
from app.core import outbound_http
from app.core.config import extra_ca_certs, verify_tls
from app.semantic_index.embedding import azure_openai as embeddings
from app.semantic_index.vector_store.settings import QdrantSettings
from app.soda.client import SodaMetadataClient
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.users import oidc_service
from app.users.oidc_settings import AuthSettings

ENDPOINTS = (
    "https://service-a.example",
    "https://service-b.internal",
    "https://private-gateway.example/integration",
    "https://public-gateway.example/integration",
)


@pytest.fixture(autouse=True)
def tls_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    # Local deployment files must not choose the policy exercised by these tests.
    monkeypatch.setenv("ENV", "DEVELOPMENT")
    monkeypatch.delenv("VERIFY_TLS", raising=False)
    monkeypatch.delenv("EXTRA_CA_CERTS", raising=False)
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("OIDC_ENABLED", "false")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    monkeypatch.setattr(
        outbound_http, "CA_BUNDLE_PATH", tmp_path / ".certificates" / "ca-bundle.pem"
    )
    outbound_http._tls_verification.cache_clear()
    yield
    outbound_http._tls_verification.cache_clear()


@pytest.mark.parametrize("environment", ["DEVELOPMENT", "PRODUCTION", "test"])
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, True),
        ("true", True),
        ("false", False),
        (" TRUE ", True),
        ("FALSE", False),
        ("1", True),
        ("0", False),
        ('"true"', True),
        ('"TrUe"', True),
        ("'true'", True),
        ('"1"', True),
        ("'1'", True),
        ('"false"', False),
        ("'FALSE'", False),
        ('"0"', False),
        (" ' 1 ' ", True),
    ],
)
def test_tls_configuration_matrix(monkeypatch, environment, value, expected) -> None:
    # Production must reject an explicit false, never silently repair it.
    monkeypatch.setenv("ENV", environment)
    if value is not None:
        monkeypatch.setenv("VERIFY_TLS", value)
    if environment == "PRODUCTION" and not expected:
        with pytest.raises(
            RuntimeError, match="VERIFY_TLS=false is not permitted in PRODUCTION"
        ):
            verify_tls()
    else:
        assert verify_tls() is expected


@pytest.mark.parametrize("environment", ["DEVELOPMENT", "PRODUCTION", "test"])
@pytest.mark.parametrize(
    "value",
    [
        "",
        "treu",
        "secret-invalid-value",
        "yes",
        "2",
        '"true',
        'true"',
        "'true\"",
        '""',
        '""true""',
    ],
)
def test_invalid_boolean_warns_and_enables_verification(
    monkeypatch, caplog, value, environment
) -> None:
    monkeypatch.setenv("ENV", environment)
    monkeypatch.setenv("VERIFY_TLS", value)
    with caplog.at_level(logging.WARNING):
        assert verify_tls() is True
        assert outbound_http.outbound_tls_verification() is True
    assert (
        "Invalid VERIFY_TLS value; defaulting to true. "
        "TLS certificate verification remains enabled."
    ) in caplog.text
    assert "secret-invalid-value" not in caplog.text
    assert "TLS certificate verification is DISABLED" not in caplog.text


@pytest.mark.parametrize(
    ("environment", "value", "message", "reaches_database"),
    [
        (
            "PRODUCTION",
            "false",
            "VERIFY_TLS=false is not permitted in PRODUCTION",
            False,
        ),
        ("PRODUCTION", "true", "database gate reached", True),
        ("PRODUCTION", "1", "database gate reached", True),
        ("PRODUCTION", '"true"', "database gate reached", True),
        (
            "PRODUCTION",
            "0",
            "VERIFY_TLS=false is not permitted in PRODUCTION",
            False,
        ),
        (
            "PRODUCTION",
            '"false"',
            "VERIFY_TLS=false is not permitted in PRODUCTION",
            False,
        ),
        ("DEVELOPMENT", "true", "database gate reached", True),
        ("DEVELOPMENT", "1", "database gate reached", True),
        ("DEVELOPMENT", '"true"', "database gate reached", True),
        ("DEVELOPMENT", "false", "database gate reached", True),
        ("DEVELOPMENT", '"false"', "database gate reached", True),
        ("DEVELOPMENT", "0", "database gate reached", True),
        ("DEVELOPMENT", "invalid", "database gate reached", True),
        ("PRODUCTION", "invalid", "database gate reached", True),
        ("DEVELOPMENT", "", "database gate reached", True),
        ("PRODUCTION", "", "database gate reached", True),
    ],
)
def test_startup_enforces_tls_policy_and_warns_for_disabled_or_invalid_settings(
    monkeypatch, caplog, environment, value, message, reaches_database
) -> None:
    # Stop at the migration gate so startup checks never contact a database or provider.
    monkeypatch.setenv("ENV", environment)
    monkeypatch.setenv("VERIFY_TLS", value)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-secret-not-for-logs")
    database = MagicMock(side_effect=RuntimeError("database gate reached"))
    agent = MagicMock()
    monkeypatch.setattr(main, "require_current_revision", database)
    monkeypatch.setattr(main, "agent_lifespan", agent)
    with caplog.at_level(logging.WARNING), pytest.raises(RuntimeError, match=message):
        with TestClient(main.app):
            pytest.fail("Startup unexpectedly passed the migration gate")
    assert database.called is reaches_database
    agent.assert_not_called()
    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING
        and "TLS certificate verification is DISABLED" in record.getMessage()
    ]
    assert warnings == (
        [
            "TLS certificate verification is DISABLED for outbound API connections. "
            "Development use only."
        ]
        if environment == "DEVELOPMENT" and value in {"false", '"false"', "0"}
        else []
    )
    assert "synthetic-secret-not-for-logs" not in caplog.text
    if value in {"invalid", ""}:
        assert "Invalid VERIFY_TLS value; defaulting to true." in caplog.text


@pytest.mark.parametrize("endpoint", ENDPOINTS)
@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("provider", ["openai", "azure_openai"])
def test_generation_tls_has_no_hostname_or_provider_specific_bypass(
    monkeypatch, endpoint, enabled, provider
) -> None:
    # The same flag reaches both transports for every URL; endpoint routing stays configurable.
    monkeypatch.setenv("VERIFY_TLS", str(enabled).lower())
    monkeypatch.setenv("OPENAI_BASE_URL", endpoint)
    settings = AgentSettings(
        provider=provider,
        azure_endpoint=HttpUrl(endpoint),
        api_key=SecretStr("synthetic-key"),
        timeout_seconds=45,
        max_retries=3,
    )
    adapter = providers.generation_provider(settings)
    with patch.object(
        providers, "DefaultHttpxClient", wraps=providers.DefaultHttpxClient
    ) as transport:
        with adapter.sync_client() as client:
            assert str(client.base_url).startswith(endpoint)
            assert client.max_retries == 3
            assert client.timeout == 45
            transport.assert_called_once_with(verify=enabled, timeout=45)
        assert client.is_closed()

    async def scenario() -> None:
        with patch.object(
            providers,
            "DefaultAsyncHttpxClient",
            wraps=providers.DefaultAsyncHttpxClient,
        ) as transport:
            async with adapter.async_client() as client:
                assert str(client.base_url).startswith(endpoint)
                assert client.max_retries == 3
                assert client.timeout == 45
                transport.assert_called_once_with(verify=enabled, timeout=45)
            assert client.is_closed()

    asyncio.run(scenario())


@pytest.mark.parametrize("endpoint", ENDPOINTS)
@pytest.mark.parametrize("enabled", [True, False])
def test_hosted_embeddings_receive_shared_tls_without_changing_endpoint(
    monkeypatch, endpoint, enabled
) -> None:
    monkeypatch.setenv("VERIFY_TLS", str(enabled).lower())
    backend = embeddings.AzureOpenAIEmbeddingBackend(
        embeddings.AzureEmbeddingSettings(
            endpoint=endpoint, api_key=SecretStr("synthetic-key")
        )
    )
    with patch.object(
        embeddings, "DefaultHttpxClient", wraps=embeddings.DefaultHttpxClient
    ) as transport:
        with backend._get_client() as client:
            assert str(client.base_url).startswith(endpoint + "/openai/")
            transport.assert_called_once_with(verify=enabled, timeout=30)
            assert backend._get_client() is client


@pytest.mark.parametrize("endpoint", ENDPOINTS)
@pytest.mark.parametrize("enabled", [True, False])
def test_unity_catalog_tls_context_is_per_client(
    monkeypatch, endpoint, enabled
) -> None:
    monkeypatch.setenv("VERIFY_TLS", str(enabled).lower())
    host = HttpUrl(endpoint).host
    assert host is not None
    with patch(
        "app.unity_catalog.connector.client.httpx.Client", wraps=httpx2.Client
    ) as handler:
        UnityCatalogRestClient(host, 443, "synthetic-token", timeout_seconds=10)
    context = handler.call_args.kwargs["verify"]
    assert isinstance(context, ssl.SSLContext)
    assert context.check_hostname is enabled
    assert context.verify_mode == (ssl.CERT_REQUIRED if enabled else ssl.CERT_NONE)
    # An unrelated context retains Python's verified defaults even after this client disables TLS.
    unrelated = ssl.create_default_context()
    assert unrelated.check_hostname
    assert unrelated.verify_mode == ssl.CERT_REQUIRED


def test_global_api_flag_does_not_weaken_qdrant_policy(monkeypatch) -> None:
    monkeypatch.setenv("VERIFY_TLS", "false")
    assert verify_tls() is False
    assert QdrantSettings(url="https://vectors.example").verify_tls is True
    with pytest.raises(ValidationError, match="TLS verification is required"):
        QdrantSettings(url="https://vectors.example", verify_tls=False)


@pytest.mark.parametrize("enabled", [True, False])
def test_oidc_transport_configuration_is_unaffected(monkeypatch, enabled) -> None:
    # Identity discovery and token exchange remain entirely under Authlib's verified transport.
    monkeypatch.setenv("VERIFY_TLS", str(enabled).lower())
    settings = AuthSettings(
        auth_mode="oidc",
        oidc_enabled=True,
        oidc_issuer_url="https://accounts.google.com",
        oidc_client_id="synthetic-client",
        oidc_client_secret=SecretStr("synthetic-secret"),
        oidc_redirect_uri="https://marketplace.example/api/auth/oidc/callback",
        oidc_frontend_url="https://marketplace.example/",
    )
    with patch.object(oidc_service, "OAuth") as oauth:
        oidc_service.provider(settings)
    assert oauth.return_value.register.call_args.kwargs["client_kwargs"] == {
        "scope": settings.oidc_scopes,
        "code_challenge_method": "S256",
        "token_endpoint_auth_method": "client_secret_post",
        "timeout": 15,
    }


def _make_test_ca(
    path: Path, common_name: str
) -> tuple[ec.EllipticCurvePrivateKey, x509.Name]:
    # Generate only temporary roots so trust tests are independent of deployment material.
    root_key = ec.generate_private_key(ec.SECP256R1())
    root_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    now = datetime.now(UTC)
    root_certificate = (
        x509.CertificateBuilder()
        .subject_name(root_name)
        .issuer_name(root_name)
        .public_key(root_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
        .sign(root_key, hashes.SHA256())
    )
    path.write_bytes(root_certificate.public_bytes(serialization.Encoding.PEM))
    return root_key, root_name


@pytest.fixture
def test_root_ca(tmp_path: Path) -> Path:
    # This independent root covers bundle composition and rotation.
    path = tmp_path / "extra-root.pem"
    _make_test_ca(path, "Additional Test Root")
    return path


def make_test_tls_context(tmp_path: Path) -> tuple[ssl.SSLContext, Path]:
    # A local test CA signs the loopback HTTPS API certificate.
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    root_path = tmp_path / "test-ca.pem"
    root_key, root_name = _make_test_ca(root_path, "Test API Root")
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(root_name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), False)
        .sign(root_key, hashes.SHA256())
    )
    cert_path, key_path = tmp_path / "cert.pem", tmp_path / "key.pem"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_path, key_path)
    return context, root_path


@pytest.fixture
def self_signed_api(tmp_path: Path) -> Iterator[tuple[int, Path]]:
    # Serve fixture responses through the same local CA as the connector tests.
    context, root_path = make_test_tls_context(tmp_path)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                b'{"data":[],"object":"list","catalogs":[],"content":[],"last":true}'
            )

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        yield server.server_port, root_path
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_soda_uses_approved_endpoint_and_verified_tls(
    monkeypatch, self_signed_api, caplog
):
    # The loopback server tests real DNS and TLS without accepting untrusted certificates or hostnames.
    port, ca = self_signed_api
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv(
        "SOURCE_EGRESS_ALLOWLIST", f'["localhost:{port}","127.0.0.1:{port}"]'
    )
    caplog.set_level(logging.DEBUG)
    token = SecretStr("synthetic-connection-token")
    with pytest.raises(SourceDestinationDenied):
        SodaMetadataClient("unapproved.example.test", port, "test", token)
    soda = SodaMetadataClient("localhost", port, "test", token)
    with pytest.raises(ConnectorConnectionError):
        soda.probe()
    monkeypatch.setenv("EXTRA_CA_CERTS", str(ca))
    soda.probe()
    with pytest.raises(ConnectorConnectionError):
        SodaMetadataClient("127.0.0.1", port, "test", token).probe()
    assert token.get_secret_value() not in caplog.text
    assert soda.headers["Authorization"] not in caplog.text


@pytest.mark.parametrize("trust_mode", ["default", "disabled", "extra", "invalid"])
@pytest.mark.parametrize("provider", ["openai", "azure_openai"])
def test_real_https_rejects_untrusted_certificate_unless_explicitly_disabled(
    monkeypatch, self_signed_api, trust_mode, provider
) -> None:
    port, certificate = self_signed_api
    monkeypatch.setenv(
        "VERIFY_TLS",
        "invalid" if trust_mode == "invalid" else str(trust_mode != "disabled").lower(),
    )
    endpoint = f"https://localhost:{port}"
    monkeypatch.setenv("OPENAI_BASE_URL", endpoint)
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")
    if trust_mode == "extra":
        monkeypatch.setenv("EXTRA_CA_CERTS", str(certificate))
    adapter = providers.generation_provider(
        AgentSettings(
            provider=provider,
            azure_endpoint=HttpUrl(endpoint),
            api_key=SecretStr("synthetic-key"),
            max_retries=0,
        )
    )
    with adapter.sync_client() as client:
        if trust_mode in {"default", "invalid"}:
            with pytest.raises(APIConnectionError):
                client.models.list()
        else:
            assert client.models.list().data == []

    async def scenario() -> None:
        async with adapter.async_client() as client:
            if trust_mode in {"default", "invalid"}:
                with pytest.raises(APIConnectionError):
                    await client.models.list()
            else:
                assert (await client.models.list()).data == []

    asyncio.run(scenario())
    rest = UnityCatalogRestClient(
        "localhost", port, "synthetic-token", timeout_seconds=10
    )
    if trust_mode in {"default", "invalid"}:
        with pytest.raises(ConnectorConnectionError):
            list(rest.list_catalogs())
    else:
        assert list(rest.list_catalogs()) == []
    backend = embeddings.AzureOpenAIEmbeddingBackend(
        embeddings.AzureEmbeddingSettings(
            endpoint=endpoint, api_key=SecretStr("synthetic-key"), max_retries=0
        )
    )
    with backend._get_client() as client:
        if trust_mode in {"default", "invalid"}:
            with pytest.raises(APIConnectionError):
                client.models.list()
        else:
            assert client.models.list().data == []


@pytest.mark.parametrize("value", [None, "", "   "])
def test_default_trust_does_not_create_bundle(monkeypatch, value) -> None:
    if value is not None:
        monkeypatch.setenv("EXTRA_CA_CERTS", value)
    assert outbound_http.outbound_tls_verification() is True
    assert not outbound_http.CA_BUNDLE_PATH.exists()


@pytest.mark.parametrize("endpoint", ENDPOINTS)
@pytest.mark.parametrize("environment", ["DEVELOPMENT", "PRODUCTION"])
def test_combined_bundle_preserves_public_trust_and_is_url_independent(
    monkeypatch, caplog, endpoint, environment, test_root_ca
) -> None:
    # Compare every public root, not just the presence of the supplied private CA.
    monkeypatch.setenv("OPENAI_BASE_URL", endpoint)
    monkeypatch.setenv("ENV", environment)
    monkeypatch.setenv("EXTRA_CA_CERTS", str(test_root_ca))
    original_public_bundle = Path(certifi.where()).read_bytes()
    original_system_roots = set(ssl.create_default_context().get_ca_certs(True))
    with caplog.at_level(logging.INFO):
        outbound_http.initialize_outbound_tls()
    context = outbound_http.outbound_tls_verification()
    assert isinstance(context, ssl.SSLContext)
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    bundle = outbound_http.CA_BUNDLE_PATH.read_bytes()
    bundle_roots = set(
        ssl.create_default_context(
            cafile=str(outbound_http.CA_BUNDLE_PATH)
        ).get_ca_certs(True)
    )
    public_roots = set(
        ssl.create_default_context(cafile=certifi.where()).get_ca_certs(True)
    )
    assert public_roots <= bundle_roots
    assert public_roots <= set(context.get_ca_certs(True))
    extra = x509.load_pem_x509_certificate(test_root_ca.read_bytes())
    assert extra.public_bytes(serialization.Encoding.DER) in bundle_roots
    assert extra.public_bytes(serialization.Encoding.DER) in context.get_ca_certs(True)
    assert Path(certifi.where()).read_bytes() == original_public_bundle
    assert "Additional trusted CA certificates configured: 1" in caplog.text
    assert "BEGIN CERTIFICATE" not in caplog.text
    # Startup replacement is deterministic, and normal contexts never gain the extra root.
    outbound_http.initialize_outbound_tls()
    assert outbound_http.CA_BUNDLE_PATH.read_bytes() == bundle
    assert set(ssl.create_default_context().get_ca_certs(True)) == original_system_roots


def test_multiple_ca_files_and_multiple_certificates_in_one_file(
    monkeypatch, tmp_path, self_signed_api, caplog, test_root_ca
) -> None:
    _, local_certificate = self_signed_api
    combined_input = tmp_path / "multiple.pem"
    combined_input.write_bytes(
        test_root_ca.read_bytes() + local_certificate.read_bytes()
    )
    for value in (
        f"{test_root_ca}, {local_certificate}",
        str(combined_input),
    ):
        monkeypatch.setenv("EXTRA_CA_CERTS", value)
        with caplog.at_level(logging.INFO):
            outbound_http.initialize_outbound_tls()
        actual = set(
            ssl.create_default_context(
                cafile=str(outbound_http.CA_BUNDLE_PATH)
            ).get_ca_certs(True)
        )
        for path in (test_root_ca, local_certificate):
            assert (
                x509.load_pem_x509_certificate(path.read_bytes()).public_bytes(
                    serialization.Encoding.DER
                )
                in actual
            )
    assert "Additional trusted CA certificates configured: 2" in caplog.text


def test_startup_reloads_changed_certificate_files(
    monkeypatch, tmp_path, self_signed_api, test_root_ca
):
    # Rotation at the same configured path must replace both the bundle and the cached context.
    _, local_certificate = self_signed_api
    configured = tmp_path / "rotating.pem"
    configured.write_bytes(test_root_ca.read_bytes())
    monkeypatch.setenv("EXTRA_CA_CERTS", str(configured))
    outbound_http.initialize_outbound_tls()
    previous = outbound_http.CA_BUNDLE_PATH.read_bytes()
    previous_context = outbound_http.outbound_tls_verification()
    configured.write_bytes(local_certificate.read_bytes())
    outbound_http.initialize_outbound_tls()
    context = outbound_http.outbound_tls_verification()
    assert isinstance(context, ssl.SSLContext)
    assert context is not previous_context
    assert outbound_http.CA_BUNDLE_PATH.read_bytes() != previous
    assert x509.load_pem_x509_certificate(local_certificate.read_bytes()).public_bytes(
        serialization.Encoding.DER
    ) in context.get_ca_certs(True)


def test_development_escape_hatch_with_extra_ca_retains_warning(
    monkeypatch, caplog, test_root_ca
):
    monkeypatch.setenv("VERIFY_TLS", "false")
    monkeypatch.setenv("EXTRA_CA_CERTS", str(test_root_ca))
    with caplog.at_level(logging.INFO):
        outbound_http.initialize_outbound_tls()
    assert outbound_http.outbound_tls_verification() is False
    assert outbound_http.CA_BUNDLE_PATH.is_file()
    assert "Additional trusted CA certificates configured: 1" in caplog.text
    assert "TLS certificate verification is DISABLED" in caplog.text


def test_valid_certificate_with_trailing_noncertificate_material_fails(
    monkeypatch, tmp_path, test_root_ca
):
    path = tmp_path / "mixed.pem"
    path.write_bytes(test_root_ca.read_bytes() + b"private-invalid-content")
    monkeypatch.setenv("EXTRA_CA_CERTS", str(path))
    with pytest.raises(RuntimeError, match="expected valid PEM certificates") as error:
        outbound_http.initialize_outbound_tls()
    assert "private-invalid-content" not in str(error.value)


def test_bundle_write_failure_aborts_initialization(monkeypatch, test_root_ca):
    monkeypatch.setenv("EXTRA_CA_CERTS", str(test_root_ca))
    with patch.object(
        outbound_http,
        "NamedTemporaryFile",
        side_effect=PermissionError("private details"),
    ):
        with pytest.raises(
            RuntimeError, match="Could not initialize outbound API CA bundle"
        ):
            outbound_http.initialize_outbound_tls()
    assert not outbound_http.CA_BUNDLE_PATH.exists()


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "does not exist"),
        (b"", "is empty"),
        (b"not a certificate", "expected valid PEM certificates"),
        (
            b"-----BEGIN CERTIFICATE-----\ninvalid\n-----END CERTIFICATE-----",
            "expected valid PEM certificates",
        ),
    ],
)
@pytest.mark.parametrize("enabled", [True, False])
def test_invalid_extra_certificate_aborts_startup_before_services(
    monkeypatch, tmp_path, content, message, enabled
) -> None:
    path = tmp_path / "invalid.pem"
    if content is not None:
        path.write_bytes(content)
    monkeypatch.setenv("VERIFY_TLS", str(enabled).lower())
    monkeypatch.setenv("EXTRA_CA_CERTS", str(path))
    database, agent = MagicMock(), MagicMock()
    monkeypatch.setattr(main, "require_current_revision", database)
    monkeypatch.setattr(main, "agent_lifespan", agent)
    with pytest.raises(RuntimeError, match=message), TestClient(main.app):
        pytest.fail("Invalid trust configuration started")
    database.assert_not_called()
    agent.assert_not_called()
    assert not outbound_http.CA_BUNDLE_PATH.exists()


def test_unreadable_ca_file_fails_without_exposing_contents(
    monkeypatch, test_root_ca
) -> None:
    monkeypatch.setenv("EXTRA_CA_CERTS", str(test_root_ca))
    with patch.object(
        Path, "read_bytes", side_effect=PermissionError("private details")
    ):
        with pytest.raises(
            RuntimeError, match="certificate file is unreadable"
        ) as error:
            outbound_http.initialize_outbound_tls()
    assert "private details" not in str(error.value)


def test_production_cannot_disable_verification_with_extra_ca(
    monkeypatch, test_root_ca
) -> None:
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv("VERIFY_TLS", "false")
    monkeypatch.setenv("EXTRA_CA_CERTS", str(test_root_ca))
    with (
        pytest.raises(
            RuntimeError, match="VERIFY_TLS=false is not permitted in PRODUCTION"
        ),
        TestClient(main.app),
    ):
        pytest.fail("Insecure production configuration started")


def test_ca_paths_are_relative_to_server_not_launch_directory(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    relative = Path("operator-ca.pem")
    monkeypatch.setenv("EXTRA_CA_CERTS", str(relative))
    assert extra_ca_certs() == (Path(__file__).resolve().parents[2] / relative,)


@pytest.mark.parametrize("value", [",", "a.pem,", ",a.pem", "a.pem, ,b.pem"])
def test_extra_ca_list_rejects_empty_entries(monkeypatch, value):
    monkeypatch.setenv("EXTRA_CA_CERTS", value)
    with pytest.raises(RuntimeError, match="expected comma-separated PEM paths"):
        outbound_http.initialize_outbound_tls()
