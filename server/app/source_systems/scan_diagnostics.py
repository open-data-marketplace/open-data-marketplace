"""Fixed explanations preserve actionable causes without retaining provider text or names."""

from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException

from app.connectors.errors import ConnectorError
from app.core.config import EncryptionConfigurationError
from app.core.credentials import CredentialDecryptionError

Stage = Literal[
    "connection", "list_catalogs", "read_metadata", "finalization", "execution"
]
Severity = Literal["warning", "error"]
VISIBILITY_LIMITS = frozenset({"visibility_unverified", "browse_only_visibility"})
VISIBILITY_NOTICE = (
    "The source may only show metadata visible to the scan account. "
    "Assets not seen in visibility-limited areas are kept and are not marked as missing."
)


@dataclass(frozen=True)
class Guidance:
    # Every public explanation states the cause and the next useful operator action.
    message: str
    action: str


GUIDANCE: dict[str, Guidance] = {
    "tag_discovery_incomplete": Guidance(
        "Some Unity Catalog tag assignments could not be enumerated. Existing tags were retained on affected assets.",
        "Check the configured identity’s tag visibility and the source endpoint, then rerun the scan.",
    ),
    "lineage_incomplete": Guidance(
        "Some lineage extraction mechanisms could not complete.",
        "Review lineage phase results, deployed source capabilities, warehouse access and system-table permissions. Existing relationships are retained.",
    ),
    "sql_enrichment_partial": Guidance(
        "Some SQL enrichment phases could not be completed.",
        "Review SQL phase results, warehouse permissions, optional capability availability and configured extraction limits. Successful metadata is retained.",
    ),
    "filter_configuration_changed": Guidance(
        "Filter Groups changed during the scan.",
        "Start a new scan to use the saved filters. The current transaction was rolled back.",
    ),
    "authentication_failed": Guidance(
        "The source rejected the configured credentials.",
        "Check that the credentials or token are valid and have not expired. Update the connection and test it before retrying.",
    ),
    "permission_denied": Guidance(
        "The source denied access to requested metadata.",
        "Ask the source administrator to verify metadata-read permissions for the configured identity, then retry.",
    ),
    "request_timeout": Guidance(
        "The source request timed out before retrieval completed.",
        "Check source availability and network connectivity, then retry. If timeouts recur, review the connection timeout and scan scope.",
    ),
    "connection_unavailable": Guidance(
        "The source could not be reached.",
        "Check the source endpoint, network connectivity and source availability. Test the connection before retrying.",
    ),
    "credentials_unavailable": Guidance(
        "The saved source credentials could not be decrypted.",
        "Ask the Marketplace administrator to check credential encryption configuration, then save and test the source credentials again.",
    ),
    "invalid_configuration": Guidance(
        "The source connection configuration is invalid.",
        "Review the endpoint, protocol and authentication settings, then test the connection before retrying.",
    ),
    "certificate_validation_failed": Guidance(
        "The source TLS certificate could not be verified.",
        "Ask the administrator to check the certificate chain and configured trusted certificates, then test the connection again.",
    ),
    "rate_limited": Guidance(
        "The source request limit was reached.",
        "Wait for the source rate limit to reset. If this recurs, reduce the configured request rate or concurrent scans.",
    ),
    "service_unavailable": Guidance(
        "The source service could not complete the request.",
        "Check source health and retry after the service recovers.",
    ),
    "incomplete_discovery": Guidance(
        "The scan ended before discovery was confirmed complete. No specific cause was recorded.",
        "Use the run and correlation IDs to investigate server logs before retrying.",
    ),
    "discovery_warnings": Guidance(
        "The scan completed with metadata retrieval warnings.",
        "Review the grouped diagnostics, resolve the reported issues, then rerun the scan.",
    ),
    "enumeration_failed": Guidance(
        "The source metadata listing could not be completed.",
        "Check source health and the supported connector API. Use the correlation ID to investigate server logs if the connection test succeeds.",
    ),
    "browse_only_visibility": Guidance(
        "Unity Catalog returned selective metadata. Unseen Assets were preserved.",
        "Check the configured identity's metadata visibility for the affected scope.",
    ),
    "visibility_unverified": Guidance(
        "The source listed visible metadata without proof that the listing was unfiltered.",
        "Review provider visibility before treating an unseen Asset as removed.",
    ),
    "column_metadata_unavailable": Guidance(
        "Some requested column metadata was unavailable.",
        "Verify column-metadata visibility for the configured identity and retry the scan.",
    ),
    "ambiguous_identity": Guidance(
        "Conflicting source identities prevented safe metadata import.",
        "Ask the source administrator to resolve conflicting identifiers, then rerun the scan.",
    ),
    "source_changed_during_discovery": Guidance(
        "Source metadata changed while it was being read.",
        "Retry when source metadata is stable.",
    ),
    "domain_conflicts": Guidance(
        "Conflicting Data Domain assignments were held out of import.",
        "Review and resolve the published domain-mapping rules, then rerun the scan.",
    ),
    "stale_worker": Guidance(
        "The scan worker stopped reporting progress.",
        "Check worker availability and server logs. Committed results remain available; start a new scan or allow queued durable work to resume.",
    ),
    "request_interrupted": Guidance(
        "The catalog-listing request ended without a confirmed result.",
        "Check application availability and server logs, then request the catalog list again.",
    ),
    "setup_changed": Guidance(
        "Source settings changed while this operation was running.",
        "Review the current settings and start a new operation.",
    ),
    "request_authority_revoked": Guidance(
        "The requester no longer has permission to operate this Source system.",
        "Ask an authorized Source operator to submit a new request.",
    ),
    "cancelled": Guidance(
        "The operation was cancelled before completion.",
        "Review the cancellation and start a new operation if the work is still required.",
    ),
    "unknown_failure": Guidance(
        "The operation could not complete. No specific cause was recorded.",
        "Use the run and correlation IDs to investigate server logs before retrying.",
    ),
}
ALIASES = {
    "incomplete_scanning": "incomplete_discovery",
    "source_unavailable": "connection_unavailable",
    "schema_unavailable": "permission_denied",
    "forbidden": "permission_denied",
    "ConnectorAuthenticationError": "authentication_failed",
    "ConnectorPermissionError": "permission_denied",
    "ConnectorConnectionError": "connection_unavailable",
    "ConnectorConfigurationError": "invalid_configuration",
    "ConnectorDiscoveryError": "enumeration_failed",
    "catalog_worker_failed": "unknown_failure",
    "Discovery cancelled": "cancelled",
    "discovery_cancelled": "cancelled",
    "worker_shutdown": "cancelled",
    "user_cancelled": "cancelled",
    "application_scan_authorization_changed": "request_authority_revoked",
    "invalid_metadata": "enumeration_failed",
    "schema_enumeration_failed": "enumeration_failed",
    "relation_metadata_unavailable": "enumeration_failed",
    "Container enumeration incomplete": "incomplete_discovery",
    "Ambiguous source identities held out of import": "ambiguous_identity",
}


def safe_code(code: str | None) -> str:
    # Unknown values are never echoed: even an apparent code can contain a provider secret or object name.
    normalized = ALIASES.get(code or "", code or "")
    return normalized if normalized in GUIDANCE else "unknown_failure"


def guidance(code: str | None) -> Guidance:
    # Historical failures receive honest guidance rather than an invented diagnosis.
    return GUIDANCE[safe_code(code)]


def exception_code(error: Exception) -> str:
    # Exception types and fixed adapter codes carry evidence; exception strings never enter history.
    if isinstance(error, (EncryptionConfigurationError, CredentialDecryptionError)):
        return "credentials_unavailable"
    if isinstance(error, HTTPException):
        return {
            403: "request_authority_revoked",
            409: "setup_changed",
            422: "invalid_configuration",
        }.get(error.status_code, "unknown_failure")
    if isinstance(error, ConnectorError):
        return safe_code(
            error.error_code
            if error.error_code != "test_failed"
            else "enumeration_failed"
        )
    return safe_code(getattr(error, "code", None))


def failure_message(code: str) -> str:
    # Existing API consumers also receive a safe explanation and a concrete recovery action.
    explanation = guidance(code)
    return f"{explanation.message} {explanation.action}"
