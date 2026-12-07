"""PostgreSQL connection options, independent of Marketplace's MySQL storage."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PostgreSQLConnectionOptions(BaseModel):
    # An empty schema selection means every accessible non-system schema in this database.
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    connect_timeout: int = Field(default=10, ge=1, le=120)
    statement_timeout: int = Field(default=30000, ge=1, le=300000)
    schemas: list[str] | None = Field(default=None, max_length=100)
    include_view_definitions: bool = False

    @field_validator("schemas")
    @classmethod
    def unique_schema_names(cls, value: list[str] | None) -> list[str] | None:
        # Preserve exact quoted spelling while rejecting ambiguous or unbounded selection input.
        if value is not None and (
            len(value) != len(set(value))
            or any(not name or len(name) > 255 for name in value)
        ):
            raise ValueError(
                "Schema names must be nonempty, distinct and at most 255 characters"
            )
        return value


PostgreSQLSSLMode = Literal[
    "disable", "allow", "prefer", "require", "verify-ca", "verify-full"
]
