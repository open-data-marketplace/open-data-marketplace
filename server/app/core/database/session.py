from collections.abc import Generator
from os import getenv

from sqlalchemy import URL, Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.audit import service as audit_service  # noqa: F401
from app.core.config import DATABASE_URL, DatabaseSettings, database_settings

# Register scan hooks before Asset validation can import connectors during a flush.
from app.source_systems import telemetry as scan_telemetry  # noqa: F401


def application_engine(url: URL, settings: DatabaseSettings) -> Engine:
    """Bound application connections without changing operator/migration engines."""
    operator_options = url.query.get("options", getenv("PGOPTIONS", ""))
    if not isinstance(operator_options, str):
        raise ValueError("PostgreSQL connection options must be supplied once.")
    configured = create_engine(
        url,
        pool_pre_ping=True,
        pool_size=settings.pool_size,
        max_overflow=settings.max_overflow,
        pool_timeout=settings.pool_timeout_seconds,
        connect_args={
            "connect_timeout": settings.connect_timeout_seconds,
            # libpq has no per-read/write timeout; bound SQL and stalled network connections separately.
            "options": (
                # Preserve operator/test search paths while enforcing application budgets.
                f"{operator_options} "
                "-c timezone=UTC "
                f"-c statement_timeout={settings.select_timeout_ms} "
                f"-c lock_timeout={settings.lock_timeout_seconds * 1000}"
            ),
            "keepalives": 1,
            "keepalives_idle": settings.read_timeout_seconds,
            "keepalives_interval": settings.write_timeout_seconds,
            "keepalives_count": 1,
            "tcp_user_timeout": max(
                settings.read_timeout_seconds, settings.write_timeout_seconds
            )
            * 1000,
        },
    )

    return configured


engine = application_engine(DATABASE_URL, database_settings())
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
    info={"asset_history_required": True},
)


def get_db() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session
