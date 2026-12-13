"""Operator bounds for external PostgreSQL metadata scans."""

from functools import lru_cache

from pydantic import BaseModel, ConfigDict, Field

from app.core.environment import environment_value


class PostgreSQLDiscoverySettings(BaseModel):
    # A slow or oversized Source must eventually return the shared worker to other queued scans.
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    scan_timeout_seconds: float = Field(default=300, ge=0.1, le=3600)
    max_scan_bytes: int = Field(default=64 * 1024 * 1024, ge=1024, le=512 * 1024 * 1024)


@lru_cache
def postgresql_discovery_settings() -> PostgreSQLDiscoverySettings:
    # Read deployment configuration once per process, independently of saved source credentials.
    return PostgreSQLDiscoverySettings.model_validate(
        {
            key: value
            for key, name in (
                ("scan_timeout_seconds", "POSTGRESQL_SCAN_TIMEOUT_SECONDS"),
                ("max_scan_bytes", "POSTGRESQL_SCAN_MAX_METADATA_BYTES"),
            )
            if (value := environment_value(name))
        }
    )
