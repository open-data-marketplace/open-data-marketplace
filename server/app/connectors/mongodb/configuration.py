"""Bounded document discovery, with document reads disabled unless explicitly selected."""

from pydantic import BaseModel, ConfigDict, Field, field_validator


class MongoDBConnectionOptions(BaseModel):
    # Driver options remain explicit; certificate bypass flags and credential-bearing URIs are not accepted.
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    auth_source: str | None = Field(default=None, max_length=255)
    replica_set: str | None = Field(default=None, max_length=255)
    srv: bool = False
    tls: bool = True
    tls_ca_file: str | None = Field(default=None, max_length=2048)
    server_selection_timeout_ms: int = Field(default=5000, ge=100, le=120000)
    connect_timeout_ms: int = Field(default=10000, ge=100, le=120000)
    socket_timeout_ms: int = Field(default=30000, ge=100, le=120000)
    query_timeout_ms: int = Field(default=5000, ge=100, le=120000)
    scan_timeout_seconds: int = Field(default=300, ge=1, le=3600)
    collections: list[str] | None = Field(default=None, max_length=100)
    sampling: bool = False
    sample_documents: int = Field(default=100, ge=1, le=1000)
    max_depth: int = Field(default=8, ge=1, le=16)
    array_elements: int = Field(default=20, ge=1, le=100)
    max_fields: int = Field(default=500, ge=1, le=2000)
    max_sample_bytes: int = Field(default=4194304, ge=1024, le=16777216)

    @field_validator("collections")
    @classmethod
    def exact_names(cls, value: list[str] | None) -> list[str] | None:
        # Collection selection uses exact names, not inferred patterns or system namespaces.
        if value and (
            len(value) != len(set(value))
            or any(not n or n.startswith("system.") or len(n) > 255 for n in value)
        ):
            raise ValueError(
                "Use distinct non-system collection names of at most 255 characters"
            )
        return value

    @field_validator("tls_ca_file")
    @classmethod
    def local_certificate(cls, value: str | None) -> str | None:
        # Certificate configuration is an approved local file, never a URL or a traversal path.
        from pathlib import PurePosixPath

        if value and (not value.startswith("/") or ".." in PurePosixPath(value).parts):
            raise ValueError("Use an approved absolute CA certificate path")
        return value
