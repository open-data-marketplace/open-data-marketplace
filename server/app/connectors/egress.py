"""Restrict Source System transports to operator-approved destinations."""

import json
import re
from functools import lru_cache
from ipaddress import ip_address
from urllib.parse import urlsplit

from app.connectors.errors import ConnectorConfigurationError
from app.core.config import application_environment
from app.core.environment import environment_value

_DNS = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")
_DSN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,31}")


class SourceDestinationDenied(ConnectorConfigurationError):
    """Report a policy refusal without including the submitted destination."""

    user_message = "Source destination is not approved by the deployment"


class SourceTransportDenied(ConnectorConfigurationError):
    """Report a transport policy refusal without exposing source configuration."""

    user_message = (
        "Production source connections require TLS with server identity verification"
    )


def require_authenticated_source_tls(*, verified: bool) -> bool:
    """Apply production transport policy to draft tests and saved worker connections."""
    production = application_environment() == "PRODUCTION"
    if production and not verified:
        raise SourceTransportDenied()
    return production


def _host_key(host: str) -> str:
    # Normalize address spelling without performing DNS or accepting wildcard hosts.
    value = host.lower().removeprefix("[").removesuffix("]")
    try:
        return str(ip_address(value))
    except ValueError:
        if not _DNS.fullmatch(value):
            raise ValueError("Invalid source hostname") from None
        return value


@lru_cache(maxsize=8)
def _destinations(raw: str) -> frozenset[tuple[str, int]]:
    # Keep port and DSN identity exact so approving one service does not approve its neighbors.
    try:
        values = json.loads(raw)
        if not isinstance(values, list):
            raise ValueError
        approved = set()
        for value in values:
            if not isinstance(value, str):
                raise ValueError
            if value.startswith("odbc:"):
                dsn = value.removeprefix("odbc:")
                if not _DSN.fullmatch(dsn):
                    raise ValueError
                approved.add((dsn, 0))
                continue
            if not re.fullmatch(r"(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\]):[0-9]+", value):
                raise ValueError
            endpoint = urlsplit(f"//{value}")
            if not endpoint.hostname or not endpoint.port:
                raise ValueError
            approved.add((_host_key(endpoint.hostname), endpoint.port))
        return frozenset(approved)
    except ValueError:
        raise RuntimeError(
            "Invalid SOURCE_EGRESS_ALLOWLIST. Supply a JSON array of host:port or odbc:DSN entries."
        ) from None


def source_egress_policy() -> frozenset[tuple[str, int]] | None:
    """Default to closed in production and allow local development without a list."""
    raw = environment_value("SOURCE_EGRESS_ALLOWLIST")
    if raw:
        return _destinations(raw)
    return frozenset() if application_environment() == "PRODUCTION" else None


def require_source_destination(
    host: str, port: int, *, odbc: bool = False
) -> tuple[str, int] | None:
    """Check egress before credentials are used and return the approved canonical endpoint."""
    approved = source_egress_policy()
    if approved is None:
        return None
    try:
        key = (host, 0) if odbc else (_host_key(host), port)
    except ValueError:
        raise SourceDestinationDenied() from None
    if key not in approved:
        raise SourceDestinationDenied()
    return key
