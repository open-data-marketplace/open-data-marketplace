"""SQL authentication and database-scoped SQL Server configuration."""

from pydantic import BaseModel, ConfigDict, Field, field_validator

DRIVER = "ODBC Driver 18 for SQL Server"


class SQLServerConnectionOptions(BaseModel):
    # Encryption and certificate checks are independent; trusting a self-signed server is explicit.
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    encrypt: bool = True
    trust_server_certificate: bool = False
    connect_timeout: int = Field(default=10, ge=1, le=120)
    query_timeout: int = Field(default=30, ge=1, le=300)
    schemas: list[str] | None = Field(default=None, max_length=100)
    include_view_definitions: bool = False

    @field_validator("schemas")
    @classmethod
    def unique_schema_names(cls, value: list[str] | None) -> list[str] | None:
        # Schema names are exact source identifiers, not SQL or patterns.
        if value is not None and (
            len(value) != len(set(value))
            or any(not name or len(name) > 128 for name in value)
        ):
            raise ValueError(
                "Schema names must be nonempty, distinct and at most 128 characters"
            )
        return value
