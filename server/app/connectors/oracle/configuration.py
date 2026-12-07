"""Oracle normal authentication, exact owners and bounded metadata calls."""

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator


def validate_service_address(host: str, service: str) -> None:
    # ConnectParams builds Oracle descriptors without quoting arbitrary address tokens; never accept descriptor syntax here.
    if not re.fullmatch(r"[A-Za-z0-9_.:%\[\]-]+", host) or not re.fullmatch(
        r"[A-Za-z0-9_.$#-]+", service
    ):
        raise ValueError(
            "Use a host and an Oracle service name, not a connect descriptor or SID"
        )


class OracleConnectionOptions(BaseModel):
    # Service names use the shared database address field; SID and administrative login modes are unsupported.
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    connect_timeout: int = Field(default=10, ge=1, le=120)
    call_timeout: int = Field(default=30000, ge=1, le=300000)
    schemas: list[str] | None = Field(default=None, max_length=100)
    include_view_definitions: bool = False
    tls: bool = False

    @field_validator("schemas")
    @classmethod
    def unique_owners(cls, value: list[str] | None) -> list[str] | None:
        # Uppercase unquoted names and mixed-case quoted owners must both retain their provider spelling.
        if value is not None and (
            len(value) != len(set(value))
            or any(not name or len(name) > 128 for name in value)
        ):
            raise ValueError(
                "Owner names must be nonempty, distinct and at most 128 characters"
            )
        return value
