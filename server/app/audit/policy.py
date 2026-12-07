"""Central field-retention policy: which values an audit event may keep.

Audit history explains *what changed and who was accountable* without becoming a
second copy of private or secret content. Every field written into an audit event
passes through this policy. Content that already lives in an immutable revision is
referenced, never duplicated.
"""

import re
from dataclasses import dataclass, field
from enum import StrEnum


class FieldPolicy(StrEnum):
    # Ordinary governance field: old and new values may be kept.
    CAPTURE = "capture"
    # Secret or private value: only the fact that it changed is kept.
    REDACT = "redact"
    # Content held by an immutable revision: only a revision reference may be kept.
    REFERENCE_ONLY = "reference_only"


class UnregisteredAuditModelError(ValueError):
    """Raised when a model has no reviewed retention policy yet."""


# Names that indicate credentials or private content. A hash of a secret is still
# treated as secret, so "hash" is deliberately part of the match.
SENSITIVE_NAME_PATTERN = re.compile(
    r"pass(word|wd)|secret|token|api_?key|credential|authoriz|private_?key|"
    r"session|cookie|auth_?code|authorization_code|client_secret|"
    r"connection_(string|options)|encrypted|prompt|model_output|completion|"
    r"evidence|attachment|salt|otp|_hash$|^hash$|digest|signature",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ModelFieldPolicy:
    """Reviewed retention rules for one physical model and its audit subject."""

    model: str
    subject_type: str
    # Unlisted fields use this policy; REDACT means new columns are private until reviewed.
    default: FieldPolicy = FieldPolicy.REDACT
    fields: dict[str, FieldPolicy] = field(default_factory=dict)


_C = FieldPolicy.CAPTURE
_R = FieldPolicy.REDACT
_REF = FieldPolicy.REFERENCE_ONLY

# Phase 1 seeds the models whose handling is security critical or revision-backed.
# Later phases register the remaining physical models of the 14 subjects here.
_POLICIES = (
    # Feature scope contains only reviewed Boolean settings, retained even after a reset deletes its row.
    ModelFieldPolicy(
        model="domain_feature_scope",
        subject_type="data_domain",
        fields=dict.fromkeys(
            (
                "catalogue_foundation_enabled",
                "quality_remediation_enabled",
                "business_logical_modelling_enabled",
                "delivery_consumption_enabled",
                "glossary_business_terms_enabled",
                "advanced_governance_enabled",  # Historical audit receipts.
            ),
            _C,
        ),
    ),
    # Global switches carry the same non-secret Boolean values as domain settings.
    ModelFieldPolicy(
        model="application_feature_scope",
        subject_type="user",
        fields=dict.fromkeys(
            (
                "catalogue_foundation_enabled",
                "glossary_business_terms_enabled",
                "delivery_consumption_enabled",
                "business_logical_modelling_enabled",
                "quality_remediation_enabled",
            ),
            _C,
        ),
    ),
    # Existing scan receipts remain readable with their privacy rules even though new scans are excluded.
    ModelFieldPolicy(
        model="source_system_sync_run",
        subject_type="data_asset",
        default=_C,
        fields={
            "error_message": _R,
            "scope_json": _R,
            "lease_token": _R,
            "log_correlation_id": _R,
            "progress_json": _R,
        },
    ),
    ModelFieldPolicy(
        model="application_catalog_scan_request",
        subject_type="data_asset",
        fields=dict.fromkeys(
            (
                "id",
                "public_id",
                "application_id",
                "credential_id",
                "original_domain_id",
                "source_system_id",
                "catalog_id",
                "run_id",
                "metadata_outcome",
                "metadata_complete",
            ),
            _C,
        ),
    ),
    ModelFieldPolicy(
        model="users",
        subject_type="user",
        fields={
            "id": _C,
            "username": _C,
            "role": _C,
            "is_disabled": _C,
            "identity_provider": _C,
            "password": _R,
            "session_version": _R,
            # Personal contact data is not needed to explain an authority change.
            "email": _R,
            "firstname": _R,
            "lastname": _R,
        },
    ),
    ModelFieldPolicy(
        model="external_agent_token",
        subject_type="user",
        fields={
            "id": _C,
            "agent_id": _C,
            "name": _C,
            "expires_at": _C,
            "revoked_at": _C,
            "token_hash": _R,
            "token_prefix": _R,
        },
    ),
    ModelFieldPolicy(
        model="source_system_connection",
        subject_type="data_asset",
        fields={
            "id": _C,
            "source_system_id": _C,
            "connector_type": _C,
            "host": _C,
            "port": _C,
            "database_name": _C,
            "ssl_mode": _C,
            "is_enabled": _C,
            "credential_version": _C,
            "username": _R,
            "encrypted_password": _R,
            "connection_options_json": _R,
        },
    ),
    ModelFieldPolicy(
        model="business_term",
        subject_type="business_term",
        fields={
            "id": _C,
            "glossary_id": _C,
            "name": _C,
            "status": _C,
            "kind": _C,
            "business_term_owner_id": _C,
            # Definitions are versioned in business_term_revision.
            "definition": _REF,
            "published_revision_id": _C,
            "working_revision_id": _C,
        },
    ),
    ModelFieldPolicy(
        model="data_use_contract",
        subject_type="data_use_contract",
        fields={
            "id": _C,
            "use_case_id": _C,
            "status": _C,
            "start_date": _C,
            "end_date": _C,
            "current_revision_id": _C,
            "effective_revision_id": _C,
            "implemented_revision_id": _C,
            "deletion_pending": _C,
            # Free-text rationale stays in the revision and out of central history.
            "purpose": _REF,
            "justification": _REF,
        },
    ),
    ModelFieldPolicy(
        model="data_use_contract_revision",
        subject_type="data_use_contract",
        fields={
            "id": _C,
            "data_use_contract_id": _C,
            "revision_number": _C,
            "revision_type": _C,
            "revision_status": _C,
            "content_hash": _C,
            "created_by_user_id": _C,
            "created_by_agent_id": _C,
            "submitted_at": _C,
            "approved_at": _C,
            "odcs_yaml": _REF,
            "odcs_document": _REF,
            "addendums": _REF,
            "request_context": _REF,
        },
    ),
    ModelFieldPolicy(
        model="data_product_release",
        subject_type="data_product",
        fields={
            "id": _C,
            "data_product_id": _C,
            "version": _C,
            "declaration_sha256": _C,
            "schema_snapshot_sha256": _C,
            "channel": _C,
            "actor_user_id": _C,
            "actor_application_id": _C,
            "actor_agent_id": _C,
            "declaration": _REF,
            "declaration_yaml": _REF,
            "original_submitted_yaml": _REF,
        },
    ),
    ModelFieldPolicy(
        model="data_issue",
        subject_type="data_issue",
        # Issue wording lives in data_issue_revision; central history keeps only identity.
        fields={
            "id": _C,
            "reference": _C,
            "current_revision_id": _C,
            "status": _C,
            "severity": _C,
            "priority": _C,
            "category": _C,
            "closure_outcome": _C,
            "data_domain_id": _C,
            "owner_id": _C,
            "reporter_id": _C,
            "verified_by": _C,
            "closed_by": _C,
            "duplicate_of_id": _C,
            "target_at": _C,
            "closed_at": _C,
            "verified_at": _C,
        },
    ),
    ModelFieldPolicy(
        model="comments",
        subject_type="data_issue",
        fields={
            "id": _C,
            "entity_type": _C,
            "entity_id": _C,
            "author_id": _C,
            "author_agent_id": _C,
            "deleted_by": _C,
            "deleted_at": _C,
            "body": _REF,
            "deletion_reason": _R,
        },
    ),
    ModelFieldPolicy(
        model="agent_message",
        subject_type="user",
        fields={"id": _C, "request_id": _C, "prompt": _R, "answer": _R},
    ),
)
FIELD_POLICIES: dict[str, ModelFieldPolicy] = {
    policy.model: policy for policy in _POLICIES
}


def resolve_field_policy(model: str, field_name: str) -> FieldPolicy:
    """Return how a field may be retained, failing closed for unreviewed models."""
    try:
        model_policy = FIELD_POLICIES[model]
    except KeyError:
        raise UnregisteredAuditModelError(
            f"No audit field-retention policy is registered for model '{model}'"
        ) from None
    explicit = model_policy.fields.get(field_name)
    if explicit is not None:
        return explicit
    # An unreviewed field never leaks merely because its model is otherwise registered.
    if SENSITIVE_NAME_PATTERN.search(field_name):
        return FieldPolicy.REDACT
    return model_policy.default
