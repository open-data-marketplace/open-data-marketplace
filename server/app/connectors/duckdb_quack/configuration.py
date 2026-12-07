"""Validated remote endpoints and actual Quack transport options."""

import ipaddress
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator


def endpoint(host: str, port: int) -> str:
    # Accept a host, never a file path, userinfo, URL query, or SQL fragment.
    bare = host.removeprefix("[").removesuffix("]")
    if not re.fullmatch(r"[A-Za-z0-9_.:%-]+", bare) or not 1 <= port <= 65535:
        raise ValueError("Use a Quack host and port, not a URL or database file")
    if ":" in bare:
        try:
            ipaddress.IPv6Address(bare)
        except ValueError:
            raise ValueError("Invalid Quack IPv6 address") from None
        bare = f"[{bare}]"
    return f"quack:{bare}:{port}"


def local_host(host: str) -> bool:
    # Plain transport is an explicit localhost-only development option, not a DNS-based trust decision.
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


class DuckDBQuackConnectionOptions(BaseModel):
    # HTTP request timeouts are supported; heartbeat leases are not presented as SQL deadlines.
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    tls: bool = True
    ssl_fingerprint: str | None = None
    http_timeout: int = Field(default=10, ge=1, le=120)
    schemas: list[str] | None = Field(default=None, max_length=100)
    include_view_definitions: bool = False

    @field_validator("ssl_fingerprint")
    @classmethod
    def fingerprint(cls, value: str | None) -> str | None:
        # Normalize only approved SHA-256 certificate pins; never offer an ignore-verification switch.
        if not value:
            return None
        compact = value.replace(":", "")
        if not re.fullmatch(r"[0-9A-Fa-f]{64}", compact):
            raise ValueError("Use a SHA-256 certificate fingerprint")
        return ":".join(compact[i : i + 2].upper() for i in range(0, 64, 2))

    @field_validator("schemas")
    @classmethod
    def exact_schemas(cls, value: list[str] | None) -> list[str] | None:
        # Preserve quoted/mixed-case names while rejecting ambiguous selection lists.
        if value is not None and (
            len(value) != len(set(value)) or any(not n or len(n) > 255 for n in value)
        ):
            raise ValueError(
                "Schema names must be distinct, nonempty and at most 255 characters"
            )
        return value
