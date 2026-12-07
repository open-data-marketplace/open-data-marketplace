"""Connector exceptions with fixed, safe user-facing messages."""

from typing import Literal

ConnectorErrorCode = Literal[
    "test_failed",
    "rate_limited",
    "extension_unavailable",
    "protocol_incompatible",
    "request_timeout",
    "request_interrupted",
    "authentication_failed",
    "connection_unavailable",
    "permission_denied",
    "database_not_found",
    "invalid_configuration",
    "driver_unavailable",
    "certificate_validation_failed",
    "service_unavailable",
    "account_locked",
    "account_expired",
    "unsupported_authentication",
]


class ConnectorError(Exception):
    user_message = "Metadata connector operation failed"
    error_code: ConnectorErrorCode = "test_failed"

    def __init__(self) -> None:
        super().__init__(self.user_message)


class ConnectorConfigurationError(ConnectorError):
    error_code: ConnectorErrorCode = "invalid_configuration"
    user_message = "Metadata connector configuration is invalid"


class ConnectorAuthenticationError(ConnectorError):
    error_code: ConnectorErrorCode = "authentication_failed"
    user_message = "Metadata connector authentication failed"


class ConnectorConnectionError(ConnectorError):
    error_code: ConnectorErrorCode = "connection_unavailable"
    user_message = "Metadata connector could not connect to the source"


class ConnectorPermissionError(ConnectorError):
    error_code: ConnectorErrorCode = "permission_denied"
    user_message = "Metadata connector lacks permission to read source metadata"


class ConnectorDiscoveryError(ConnectorError):
    user_message = "Metadata discovery failed"


class ConnectorCancelledError(ConnectorError):
    user_message = "Metadata discovery cancelled"


class ConnectorIdentityError(ConnectorError):
    user_message = "Source identity is ambiguous; existing identities and governance were preserved"


class ConnectorTypeEvolutionError(ConnectorError):
    user_message = "Source type evolution conflicts with retained attributes or relationship constraints"


class ConnectorTimeoutError(ConnectorConnectionError):
    # A timed-out request needs different operator guidance from an unreachable endpoint.
    error_code: ConnectorErrorCode = "request_timeout"
    user_message = "Source metadata request timed out"


class ConnectorRateLimitError(ConnectorConnectionError):
    # Exhausted source quotas remain distinguishable after bounded retries.
    error_code: ConnectorErrorCode = "rate_limited"
    user_message = "Source request limit reached"


class ConnectorServiceUnavailableError(ConnectorConnectionError):
    # A responding but unhealthy source is distinct from an unreachable endpoint or an exhausted quota.
    error_code: ConnectorErrorCode = "service_unavailable"
    user_message = "Source metadata service is temporarily unavailable"
