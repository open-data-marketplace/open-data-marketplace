"""Generic ODBC accepts DSN names and keeps driver settings in operator configuration."""

import re

from pydantic import BaseModel, ConfigDict, Field

from app.connectors.errors import ConnectorConfigurationError

DSN_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,31}")


class ODBCConnectionOptions(BaseModel):
    # An empty selection accepts all schemas reported for the current connection.
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    schemas: list[str] | None = Field(default=None, max_length=100)


def validate_dsn(value: str) -> str:
    # A name can select a configured DSN but cannot supply driver or connection attributes.
    if not DSN_PATTERN.fullmatch(value):
        raise ConnectorConfigurationError()
    return value
