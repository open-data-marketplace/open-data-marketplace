"""Connector-neutral technical metadata discovery contracts."""

from app.connectors.base import MetadataConnector
from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorConfigurationError,
    ConnectorConnectionError,
    ConnectorDiscoveryError,
    ConnectorError,
    ConnectorPermissionError,
)
from app.connectors.models import (
    ConnectionTestResult,
    ConnectorCapabilities,
    DiscoveredAsset,
    DiscoveredRelationship,
    DiscoveryBatch,
    DiscoveryResult,
    DiscoveryScope,
)
from app.connectors.registry import ConnectorRegistry, create_default_registry

__all__ = [
    "ConnectionTestResult",
    "ConnectorAuthenticationError",
    "ConnectorCapabilities",
    "ConnectorConfigurationError",
    "ConnectorConnectionError",
    "ConnectorDiscoveryError",
    "ConnectorError",
    "ConnectorPermissionError",
    "ConnectorRegistry",
    "DiscoveredAsset",
    "DiscoveredRelationship",
    "DiscoveryBatch",
    "DiscoveryResult",
    "DiscoveryScope",
    "MetadataConnector",
    "create_default_registry",
]
