import logging
import os
import ssl
from base64 import b64decode, urlsafe_b64encode
from binascii import Error as Base64Error
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    model_validator,
)
from sqlalchemy import URL

from app.core.environment import (
    environment_value,
    normalize_boolean_value,
    required_environment_value,
)

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


class AccessSettings(BaseModel):
    """Application entry policy is independent of password and identity providers."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    access_mode: Literal["public", "private"]


def access_settings() -> AccessSettings:
    # Anonymous catalogue disclosure requires a deliberate production opt-in.
    default = "private" if application_environment() == "PRODUCTION" else "public"
    value = environment_value("MARKETPLACE_ACCESS_MODE", "").strip() or default
    try:
        return AccessSettings.model_validate({"access_mode": value})
    except ValidationError:
        raise RuntimeError(
            "Invalid MARKETPLACE_ACCESS_MODE: expected public or private"
        ) from None


def registration_enabled() -> bool:
    # Deployment operators can close self-registration without changing existing sign-in methods.
    default = "false" if application_environment() == "PRODUCTION" else "true"
    value = environment_value("REGISTRATION_ENABLED", default).strip().lower()
    if value == "true":
        return True
    if value == "false":
        return False
    raise RuntimeError("Invalid REGISTRATION_ENABLED: expected true or false")


def ai_mapping_worker_autostart() -> bool:
    # External process managers can own the shared mapper without disabling metadata scans.
    value = normalize_boolean_value(
        environment_value("AI_MAPPING_WORKER_AUTOSTART", "true")
    )
    if value in {"true", "1"}:
        return True
    if value in {"false", "0"}:
        return False
    raise RuntimeError(
        "Invalid AI_MAPPING_WORKER_AUTOSTART: expected true, false, 1 or 0"
    )


def product_review_worker_autostart() -> bool:
    # External process managers can run the review queue independently of the API.
    value = normalize_boolean_value(
        environment_value("PRODUCT_REVIEW_WORKER_AUTOSTART", "true")
    )
    if value in {"true", "1"}:
        return True
    if value in {"false", "0"}:
        return False
    raise RuntimeError(
        "Invalid PRODUCT_REVIEW_WORKER_AUTOSTART: expected true, false, 1 or 0"
    )


def application_log_level() -> str:
    # Validate operator settings without echoing arbitrary environment input.
    value = environment_value("LOG_LEVEL", "INFO").strip().upper()
    if value in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        return value
    raise RuntimeError(
        "Invalid LOG_LEVEL: expected DEBUG, INFO, WARNING, ERROR or CRITICAL"
    )


def application_environment() -> Literal["DEVELOPMENT", "PRODUCTION"]:
    # Reuse ENV so operators select one consistent mode for the server's production protections.
    value = environment_value("ENV", "DEVELOPMENT").strip().upper()
    if value == "TEST":
        # Existing CI uses ENV=test; database-free tests retain development logging behavior.
        return "DEVELOPMENT"
    if value == "DEVELOPMENT":
        return "DEVELOPMENT"
    if value == "PRODUCTION":
        return "PRODUCTION"
    raise RuntimeError(
        "Invalid ENV configuration: use DEVELOPMENT or PRODUCTION. "
        "Server startup aborted to avoid disabling production logging protections."
    )


def verify_tls() -> bool:
    # One URL-independent policy covers application API clients, never infrastructure transports.
    value = normalize_boolean_value(os.environ.get("VERIFY_TLS", "true"))
    if value not in {"true", "false", "1", "0"}:
        logging.getLogger(__name__).warning(
            "Invalid VERIFY_TLS value; defaulting to true. "
            "TLS certificate verification remains enabled."
        )
        value = "true"
    enabled = value in {"true", "1"}
    if application_environment() == "PRODUCTION" and not enabled:
        raise RuntimeError("VERIFY_TLS=false is not permitted in PRODUCTION")
    return enabled


def extra_ca_certs() -> tuple[Path, ...]:
    # Relative deployment paths belong to the server, not the supervisor's working directory.
    value = environment_value("EXTRA_CA_CERTS", "").strip()
    if not value:
        return ()
    paths = [item.strip() for item in value.split(",")]
    if not all(paths):
        raise RuntimeError("Invalid EXTRA_CA_CERTS: expected comma-separated PEM paths")
    root = Path(__file__).resolve().parents[2]
    return tuple(root / Path(item).expanduser() for item in paths)


def client_dist_directory() -> Path | None:
    # An explicit deployment path must contain a build; local API work needs none.
    configured = environment_value("CLIENT_DIST_DIR")
    directory = (
        Path(configured).expanduser().resolve()
        if configured
        else Path(__file__).resolve().parents[3] / "client" / "dist"
    )
    if not configured and not directory.exists():
        return None
    if not (directory / "index.html").is_file():
        raise RuntimeError("Client build is missing index.html; run npm run build")
    return directory


def _database_tls(host: str) -> dict[str, str]:
    # API, workers and Alembic share the same production verification policy.
    if application_environment() != "PRODUCTION":
        return {}
    if environment_value("PGSSLMODE") != "verify-full":
        raise RuntimeError("ENV=PRODUCTION requires PGSSLMODE=verify-full")
    if any(
        not entry.strip() or "/" in entry or "@" in entry for entry in host.split(",")
    ):
        # libpq ignores TLS settings for Unix-domain sockets.
        raise RuntimeError("ENV=PRODUCTION requires a TCP DB_HOST for PostgreSQL TLS")
    root_certificate = Path(environment_value("PGSSLROOTCERT"))
    if not root_certificate.is_absolute():
        raise RuntimeError(
            "ENV=PRODUCTION requires PGSSLROOTCERT to name an absolute PEM file"
        )
    try:
        # Validate the configured CA before any production database connection is attempted.
        ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(
            cafile=str(root_certificate)
        )
    except (OSError, ValueError):
        raise RuntimeError(
            "ENV=PRODUCTION requires PGSSLROOTCERT to be a readable PEM certificate bundle"
        ) from None
    # Pin verified TLS on the URL so libpq cannot prefer GSS encryption or adopt weaker defaults later.
    return {
        "sslmode": "verify-full",
        "sslrootcert": str(root_certificate),
        "gssencmode": "disable",
    }


def database_url() -> URL:
    # Explicit credentials and transport settings keep every process on the intended database.
    host = environment_value("DB_HOST", "127.0.0.1")
    return URL.create(
        drivername="postgresql+psycopg",
        username=required_environment_value("DB_USER"),
        password=required_environment_value("DB_PASSWORD"),
        host=host,
        port=int(environment_value("DB_PORT", "5432")),
        database=required_environment_value("DB_NAME"),
        query=_database_tls(host),
    )


DATABASE_URL = database_url()


class DatabaseSettings(BaseModel):
    """Finite application I/O limits; operators must tune these against real workloads."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    connect_timeout_seconds: int = Field(default=5, ge=1, le=300)
    read_timeout_seconds: int = Field(default=10, ge=1, le=300)
    write_timeout_seconds: int = Field(default=10, ge=1, le=300)
    pool_size: int = Field(default=5, ge=1, le=50)
    max_overflow: int = Field(default=0, ge=0, le=50)
    pool_timeout_seconds: int = Field(default=5, ge=1, le=300)
    select_timeout_ms: int = Field(default=5000, ge=1, le=300000)
    lock_timeout_seconds: int = Field(default=3, ge=1, le=300)

    @model_validator(mode="after")
    def require_server_budget_before_transport(self) -> "DatabaseSettings":
        # Prefer a recoverable statement/lock error before losing the connection to a read timeout.
        if (
            self.select_timeout_ms >= self.read_timeout_seconds * 1000
            or self.lock_timeout_seconds >= self.read_timeout_seconds
        ):
            raise ValueError(
                "SELECT and lock budgets must be shorter than read timeout"
            )
        return self


def database_settings() -> DatabaseSettings:
    # Reject disabled or malformed bounds without disclosing deployment values or credentials.
    try:
        return DatabaseSettings.model_validate(
            {
                name: os.environ[f"DB_{name.upper()}"]
                for name in DatabaseSettings.model_fields
                if environment_value(f"DB_{name.upper()}")
            }
        )
    except ValidationError:
        raise RuntimeError(
            "Invalid DB timeout configuration; check DB_* timeout settings"
        ) from None


class EncryptionConfigurationError(RuntimeError):
    pass


def encryption_key() -> SecretStr:
    value = environment_value("ENCRYPTION_KEY")
    if not value:
        raise EncryptionConfigurationError("ENCRYPTION_KEY is required")
    try:
        decoded = b64decode(value, altchars=b"-_", validate=True)
    except (ValueError, Base64Error):
        raise EncryptionConfigurationError(
            "ENCRYPTION_KEY must be a URL-safe base64-encoded 32-byte Fernet key"
        ) from None
    if len(decoded) != 32 or urlsafe_b64encode(decoded).decode("ascii") != value:
        raise EncryptionConfigurationError(
            "ENCRYPTION_KEY must be a URL-safe base64-encoded 32-byte Fernet key"
        )
    return SecretStr(value)


def session_cookie_secure() -> bool:
    # Production sessions must be restricted to HTTPS, regardless of the authentication provider.
    value = (
        normalize_boolean_value(environment_value("SESSION_COOKIE_SECURE", "false"))
        or "false"
    )
    secure = value in {"true", "1"}
    if application_environment() == "PRODUCTION" and not secure:
        raise RuntimeError(
            "Server startup aborted: ENV=PRODUCTION requires SESSION_COOKIE_SECURE=true. "
            "Configure HTTPS and set SESSION_COOKIE_SECURE=true before starting the server."
        )
    if value not in {"true", "false", "1", "0"}:
        raise RuntimeError(
            "Invalid SESSION_COOKIE_SECURE: expected true, false, 1 or 0"
        )
    return secure


class JobSettings(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False, extra="forbid")

    # A default API installation must consume accepted scans without a second manual startup step.
    worker_autostart: bool = True
    worker_poll_seconds: float = Field(default=10, gt=0, le=300)
    scheduler_poll_seconds: float = Field(default=10, gt=0, le=300)
    stale_run_seconds: int = Field(default=900, ge=60)
    # Staged Unity can recover faster without changing smaller connectors or production defaults.
    unity_lease_seconds: int | None = Field(default=None, ge=60, le=3600)
    batch_size: int = Field(default=100, ge=1, le=1000)
    connection_timeout_seconds: int = Field(default=10, ge=1, le=300)
    unity_discovery_mode: Literal["legacy", "staged"] = "legacy"
    # Dedicated supervision owns this process count independently of API replicas.
    worker_processes: int = Field(default=3, ge=1, le=32)


class UnityStagingSettings(BaseModel):
    # Logical quotas bound accepted and abandoned discovery evidence before any Asset application.
    model_config = ConfigDict(frozen=True, allow_inf_nan=False, extra="forbid")
    insert_batch_size: int = Field(default=500, ge=1, le=1000)
    max_page_rows: int = Field(default=10000, ge=1, le=50000)
    max_page_bytes: int = Field(default=67108864, ge=1024, le=268435456)
    max_run_bytes: int = Field(default=1073741824, ge=1024)
    max_total_bytes: int = Field(default=8589934592, ge=1024)
    max_pages: int = Field(default=100000, ge=1)
    max_populations: int = Field(default=20000, ge=1)
    max_observations: int = Field(default=1000000, ge=1)
    max_epochs: int = Field(default=3, ge=1, le=10)
    # Off preserves phase 2A cost; verify compares against the one ordinary mutating application path.
    comparison_mode: Literal["off", "calculate", "verify"] = "off"
    comparison_batch_size: int = Field(default=500, ge=1, le=1000)
    # Rollout is pinned with the existing comparison contract; legacy remains available as the oracle.
    application_mode: Literal["legacy", "bulk"] = "legacy"
    # Unity can tune application independently; an absent row setting preserves the existing shared batch default.
    application_batch_size: int | None = Field(default=None, ge=1, le=1000)
    application_batch_bytes: int = Field(default=8388608, ge=1024, le=67108864)
    # Weighted creation work may shorten a receipt below the ordinary row ceiling; existing deployments remain unchanged.
    application_creation_cost: int | None = Field(default=None, ge=32, le=20000)
    # Opt-in grouping changes receipt replay only; provider page commits remain independent.
    enumeration_replay_count: int = Field(default=1, ge=1, le=100)
    # Only excluded catalog-list evidence can cross catalogs; positive completeness stays catalog-local.
    enumeration_replay_excluded_catalogs: bool = False
    # New staged scans may keep scope display and accepted enumeration evidence out of run JSON.
    compact_progress: bool = False
    enumeration_replay_bytes: int = Field(default=65536, ge=1024, le=1048576)
    enumeration_replay_seconds: float = Field(default=0.25, ge=0.01, le=1)
    finalization_batch_size: int = Field(default=100, ge=1, le=500)
    # Opt-in scheduling extends the same staging path; old in-flight runs retain their contract.
    concurrent_catalogs: bool = False
    discovery_global_limit: int = Field(default=3, ge=1, le=32)
    discovery_source_limit: int = Field(default=3, ge=1, le=32)
    discovery_run_limit: int = Field(default=3, ge=1, le=32)
    # Disabled by default; local trials can retry brief source-lock admission gaps without changing ordinary idle polling.
    discovery_contention_retry_seconds: float | None = Field(
        default=None, ge=0.05, le=1
    )
    # Native SQL may combine a bounded window of already admitted schema populations; zero retains independent reads.
    native_schema_batch_size: int = Field(default=20, ge=0, le=20)
    # Leaf column writes can share the same fenced receipt without exposing partial inventory.
    defer_column_writes: bool = True
    discovery_quantum_pages: int = Field(default=20, ge=1, le=20)
    # A claim yields between pages; one bounded page may cross either local soft budget.
    discovery_quantum_seconds: float = Field(default=20, ge=0.05, le=60)
    discovery_quantum_bytes: int = Field(default=67108864, ge=1024, le=268435456)
    provider_requests_per_second: float = Field(default=10, gt=0, le=1000)
    max_requests: int = Field(default=200000, ge=1)
    # Cadence is capped again at one third of each lease; fast safe units never force renewal.
    heartbeat_seconds: float = Field(default=30, ge=0.05, le=300)
    progress_seconds: float = Field(default=2, ge=0.05, le=30)
    # Diagnostic persistence is independent of scan receipts; isolated fixtures control their own sink.
    telemetry_persist: bool = True


def unity_staging_settings() -> UnityStagingSettings:
    # Keep Unity-specific rollout and safety budgets in the existing central settings module.
    try:
        return UnityStagingSettings.model_validate(
            {
                name: os.environ[f"UNITY_STAGING_{name.upper()}"]
                for name in UnityStagingSettings.model_fields
                if environment_value(f"UNITY_STAGING_{name.upper()}")
            }
        )
    except ValidationError:
        raise RuntimeError("Invalid Unity staging configuration") from None


class UnityCatalogHttpSettings(BaseModel):
    # Read retries and metadata size are explicit operator budgets, independent of smaller connectors.
    model_config = ConfigDict(frozen=True, allow_inf_nan=False, extra="forbid")
    # An operator can attest that one direct, anonymous local OSS endpoint serves unfiltered inventory.
    authoritative_oss_port: int | None = Field(default=None, ge=1, le=65535)
    max_attempts: int = Field(default=3, ge=1, le=5)
    max_response_bytes: int = Field(default=33_554_432, ge=1024, le=268_435_456)
    retry_max_delay_seconds: float = Field(default=5, ge=0, le=60)


def unity_catalog_http_settings() -> UnityCatalogHttpSettings:
    # Central validation rejects unsafe limits before opening a source connection.
    try:
        return UnityCatalogHttpSettings.model_validate(
            {
                name: os.environ[f"UNITY_CATALOG_HTTP_{name.upper()}"]
                for name in UnityCatalogHttpSettings.model_fields
                if environment_value(f"UNITY_CATALOG_HTTP_{name.upper()}")
            }
        )
    except ValidationError:
        raise RuntimeError(
            "Invalid Unity Catalog HTTP configuration; check UNITY_CATALOG_HTTP settings"
        ) from None


class SemanticIndexJobSettings(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False, extra="forbid")

    max_attempts: int = Field(default=3, ge=1, le=100)


def job_settings() -> JobSettings:
    try:
        return JobSettings.model_validate(
            {
                name: os.environ[f"SYNC_{name.upper()}"]
                for name in JobSettings.model_fields
                if environment_value(f"SYNC_{name.upper()}")
            }
        )
    except ValidationError:
        raise RuntimeError(
            "Invalid SYNC job configuration; check worker/scheduler settings"
        ) from None


def semantic_index_job_settings() -> SemanticIndexJobSettings:
    try:
        values = {}
        if environment_value("SEMANTIC_INDEX_MAX_ATTEMPTS"):
            values["max_attempts"] = os.environ["SEMANTIC_INDEX_MAX_ATTEMPTS"]
        return SemanticIndexJobSettings.model_validate(values)
    except ValidationError:
        raise RuntimeError(
            "Invalid semantic-index job configuration; "
            "check SEMANTIC_INDEX_MAX_ATTEMPTS"
        ) from None


def lineage_import_max_bytes() -> int:
    # Operators may lower the upload ceiling; hard schema bounds remain a second guard.
    return max(
        1024,
        min(int(environment_value("LINEAGE_IMPORT_MAX_BYTES", "2000000")), 2_000_000),
    )


class LineageImportSettings(BaseModel):
    # Upper bounds protect the graph planner even when operators customize limits.
    max_assets: int = Field(default=500, ge=1, le=500)
    max_relations: int = Field(default=1000, ge=1, le=1000)
    max_column_mappings: int = Field(default=1000, ge=0, le=10000)


def lineage_import_settings() -> LineageImportSettings:
    # Deployment settings can reduce accepted graph sizes without a client release.
    return LineageImportSettings.model_validate(
        {
            key: environment_value(f"LINEAGE_IMPORT_{key.upper()}", str(default))
            for key, default in (
                ("max_assets", 500),
                ("max_relations", 1000),
                ("max_column_mappings", 1000),
            )
        }
    )
