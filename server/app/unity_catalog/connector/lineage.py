"""Compatibility exports for the standalone Unity declared-lineage adapter."""

from app.unity_catalog.lineage.rest import (
    UnityDependencyLineageProvider,
    _dependency_parts,
    _provider_name,
    unity_lineage_capability,
)

__all__ = [
    "UnityDependencyLineageProvider",
    "_dependency_parts",
    "_provider_name",
    "unity_lineage_capability",
]
