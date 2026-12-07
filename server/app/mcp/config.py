import json
import os
import re
from ipaddress import IPv6Address
from typing import Self
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.core.config import application_environment
from app.core.environment import environment_value

DEFAULT_SEARCH_LIMIT = 10
MAX_SEARCH_LIMIT = 50
MAX_QUERY_LENGTH = 255
MAX_FILTER_LIST_LENGTH = 50
MAX_RELATIONSHIP_DEPTH = 3
MAX_TRAVERSED_ENTITIES = 100
MAX_RETURNED_RELATIONSHIPS = 200
DEFAULT_MINIMUM_CONSUMING_USE_CASES = 2
DEFAULT_MINIMUM_MEANINGFUL_BUSINESS_VALUES = 1


def checked_authority(value: str) -> str:
    # Accept only explicit HTTP authorities, never URL credentials, wildcards or proxy-supplied patterns.
    if not value.isascii() or any(char.isspace() for char in value):
        raise ValueError("An exact ASCII Host is required")
    parsed = urlsplit("http://" + value)
    if (
        not parsed.hostname
        or parsed.netloc != value
        or parsed.path
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
        or parsed.password is not None
        or value.endswith(":")
        or any(char in value for char in r"/\?#%")
    ):
        raise ValueError("An exact Host without URL components is required")
    port = parsed.port
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("Host port is invalid")
    if value.startswith("["):
        if not re.fullmatch(r"\[[0-9a-f:.]+\](?::[0-9]+)?", value, re.IGNORECASE):
            raise ValueError("IPv6 Host is invalid")
        IPv6Address(parsed.hostname)
    elif not re.fullmatch(
        r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*",
        parsed.hostname,
        re.IGNORECASE,
    ):
        raise ValueError("Host name is invalid")
    return value.lower()


def checked_origin(value: str) -> str:
    # Browser Origins contain a scheme and authority only; opaque/null and malformed values fail closed.
    scheme, separator, authority = value.partition("://")
    if not separator or scheme.lower() not in {"http", "https"}:
        raise ValueError("An HTTP(S) Origin is required")
    host = checked_authority(authority)
    parsed = urlsplit(f"{scheme.lower()}://{host}")
    if parsed.port == (443 if scheme.lower() == "https" else 80):
        host = host.rsplit(":", 1)[0]
    return f"{scheme.lower()}://{host}"


class McpSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    path: str = "/mcp"
    marketplace_base_url: str = ""
    # Development supports only named loopback endpoints; production must replace both lists explicitly.
    allowed_hosts: tuple[str, ...] = (
        "localhost",
        "127.0.0.1",
        "[::1]",
        "localhost:8000",
        "127.0.0.1:8000",
        "localhost:8080",
        "127.0.0.1:8080",
    )
    allowed_origins: tuple[str, ...] = (
        "http://localhost",
        "http://127.0.0.1",
        "http://[::1]",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:8080",
        "http://127.0.0.1:8080",
    )
    default_search_limit: int = Field(default=DEFAULT_SEARCH_LIMIT, ge=1)
    max_search_limit: int = Field(default=MAX_SEARCH_LIMIT, ge=1, le=MAX_SEARCH_LIMIT)
    max_query_length: int = Field(default=MAX_QUERY_LENGTH, ge=1, le=MAX_QUERY_LENGTH)
    max_filter_list_length: int = Field(
        default=MAX_FILTER_LIST_LENGTH, ge=1, le=MAX_FILTER_LIST_LENGTH
    )
    max_relationship_depth: int = Field(
        default=MAX_RELATIONSHIP_DEPTH, ge=1, le=MAX_RELATIONSHIP_DEPTH
    )
    max_traversed_entities: int = Field(
        default=MAX_TRAVERSED_ENTITIES, ge=1, le=MAX_TRAVERSED_ENTITIES
    )
    max_returned_relationships: int = Field(
        default=MAX_RETURNED_RELATIONSHIPS,
        ge=1,
        le=MAX_RETURNED_RELATIONSHIPS,
    )
    # Published Data Products with fewer consuming Use Cases than this are "limited consumption".
    minimum_consuming_use_cases: int = Field(
        default=DEFAULT_MINIMUM_CONSUMING_USE_CASES, ge=1, le=1000
    )
    # Active Use Cases need at least this many meaningful Business Values.
    minimum_meaningful_business_values: int = Field(
        default=DEFAULT_MINIMUM_MEANINGFUL_BUSINESS_VALUES, ge=1, le=100
    )

    @field_validator("allowed_hosts", "allowed_origins")
    @classmethod
    def validate_http_allowlist(
        cls, values: tuple[str, ...], info: ValidationInfo
    ) -> tuple[str, ...]:
        # An empty/malformed deployment allowlist must not silently disable the ingress boundary.
        if not values:
            raise ValueError("MCP HTTP allowlists must not be empty")
        validate = (
            checked_origin
            if info.field_name == "allowed_origins"
            else checked_authority
        )
        return tuple(dict.fromkeys(validate(value) for value in values))

    @model_validator(mode="after")
    def validate_settings(self) -> Self:
        if not self.path.startswith("/") or self.path == "/":
            raise ValueError("MCP_PATH must be a non-root absolute path")
        if self.default_search_limit > self.max_search_limit:
            raise ValueError("MCP_DEFAULT_SEARCH_LIMIT exceeds MCP_MAX_SEARCH_LIMIT")
        return self


def load_mcp_settings() -> McpSettings:
    env_fields = {
        "path": "MCP_PATH",
        "marketplace_base_url": "MARKETPLACE_BASE_URL",
        "default_search_limit": "MCP_DEFAULT_SEARCH_LIMIT",
        "max_search_limit": "MCP_MAX_SEARCH_LIMIT",
        "max_query_length": "MCP_MAX_QUERY_LENGTH",
        "max_filter_list_length": "MCP_MAX_FILTER_LIST_LENGTH",
        "max_relationship_depth": "MCP_MAX_RELATIONSHIP_DEPTH",
        "max_traversed_entities": "MCP_MAX_TRAVERSED_ENTITIES",
        "max_returned_relationships": "MCP_MAX_RETURNED_RELATIONSHIPS",
        "minimum_consuming_use_cases": "MCP_MINIMUM_CONSUMING_USE_CASES",
        "minimum_meaningful_business_values": "MCP_MINIMUM_MEANINGFUL_BUSINESS_VALUES",
    }
    values = {
        field: os.environ[environment_name]
        for field, environment_name in env_fields.items()
        if environment_value(environment_name)
    }
    try:
        for field in ("allowed_hosts", "allowed_origins"):
            raw = environment_value("MCP_" + field.upper())
            if raw:
                values[field] = json.loads(raw)
            elif application_environment() == "PRODUCTION":
                raise ValueError("Explicit MCP HTTP allowlists are required")
        return McpSettings.model_validate(values)
    except (ValidationError, ValueError):
        raise RuntimeError(
            "Invalid Marketplace MCP configuration; check MCP_ALLOWED_HOSTS and "
            "MCP_ALLOWED_ORIGINS (nonempty JSON arrays of exact Hosts and HTTP(S) Origins) "
            "and MCP tool limits. Production requires both HTTP allowlists."
        ) from None


settings = load_mcp_settings()
