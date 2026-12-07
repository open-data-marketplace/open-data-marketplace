"""Central model-to-subject coverage registry for automatic auditing.

Every mapped table must be classified here. The registry answers four questions for the
automatic listener: is the table audited, which logical subject does a row belong to,
which other subjects does the same event concern, and how may its fields be retained.
Physical tables are not subjects: several tables roll up into one of the 14 canonical
subject types, and an unclassified table fails the registry test rather than being
silently ignored.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import Connection, select
from sqlalchemy.sql.schema import Table

from app.audit.policy import FIELD_POLICIES, FieldPolicy, ModelFieldPolicy
from app.audit.vocabulary import AUDIT_SUBJECT_TYPES, AuditSubjectRelationship
from app.core.database.base import Base

Row = Mapping[str, object]
# Looks up a parent row only when the child lacks a direct reference to its subject.
Resolver = Callable[[Row, Connection], tuple[str, str] | None]


class Coverage(StrEnum):
    # Ordinary governed entity: automatic field-level events.
    AUDITED = "audited"
    # Child or association row audited under its parent subject.
    CHILD = "child"
    # Content kept in an immutable revision/release history; events carry references only.
    SPECIALIZED = "specialized"
    # Reference or seed data that only trusted maintenance contexts may change.
    MAINTENANCE = "maintenance"
    # Derived, private or high-volume operational data, excluded for a stated reason.
    EXCLUDED = "excluded"


# Coverage classes that produce audit events and therefore require a trusted actor.
COVERED = frozenset(
    {Coverage.AUDITED, Coverage.CHILD, Coverage.SPECIALIZED, Coverage.MAINTENANCE}
)
# Only these trusted internal identities may change maintenance-only reference data.
MAINTENANCE_IDENTITIES = frozenset({"internal-maintenance", "seed-loader"})


@dataclass(frozen=True)
class SubjectSpec:
    """How a row names one logical subject."""

    type: str
    # Column holding the subject's identifier; the primary key when omitted.
    column: str | None = None
    # Namespaces identifiers of physical entities that share a subject category,
    # so an agent's identifier can never be confused with a user's.
    prefix: str = ""
    relationship: AuditSubjectRelationship = "related"

    def __post_init__(self) -> None:
        assert self.type in AUDIT_SUBJECT_TYPES, self.type


@dataclass(frozen=True)
class AuditModelPolicy:
    table: str
    coverage: Coverage
    subject: SubjectSpec | None = None
    # Resolves the subject through a parent row when no direct reference exists.
    resolver: Resolver | None = None
    related: tuple[SubjectSpec, ...] = ()
    related_resolver: Resolver | None = None
    # (type column, id column) of a polymorphic target that becomes a related subject.
    target: tuple[str, str] | None = None
    redacted: frozenset[str] = frozenset()
    reference: frozenset[str] = frozenset()
    # Unlisted fields are captured unless their name looks sensitive; REDACT instead
    # keeps only an explicit allowlist, used for private or revision-held content.
    capture: frozenset[str] | None = None
    # Mutations the table supports; others are refused rather than audited as normal.
    operations: frozenset[str] = frozenset({"create", "update", "delete"})
    # Row-level events without field values, for high-volume system or import writes.
    compact: bool = False
    data_domain_column: str | None = None
    application_domain_column: str | None = None
    reason: str = ""


def _fs(*names: str) -> frozenset[str]:
    return frozenset(names)


def _subject(
    type_: str, column: str | None = None, prefix: str = "", primary: bool = True
) -> SubjectSpec:
    return SubjectSpec(type_, column, prefix, "primary" if primary else "related")


def _related(type_: str, column: str, prefix: str = "") -> SubjectSpec:
    return SubjectSpec(type_, column, prefix, "related")


# Entity vocabularies used by polymorphic targets (comments, tags, classifications).
_TARGET_SUBJECTS = {
    "data_product": "data_product",
    "business_term": "business_term",
    "glossary": "glossary",
    "use_case": "use_case",
    "data_asset": "data_asset",
    "critical_data_element": "critical_data_element",
    "data_issue": "data_issue",
    "DATA_ASSET": "data_asset",
    "CRITICAL_DATA_ELEMENT": "critical_data_element",
    "DATA_PRODUCT": "data_product",
    "TAG": "tag",
}


def polymorphic_target(
    row: Row, kind_column: str, id_column: str
) -> tuple[str, str] | None:
    """Name the subject a polymorphic row points at by its entity type and identifier."""
    subject = _TARGET_SUBJECTS.get(str(row.get(kind_column)))
    target = row.get(id_column)
    return None if subject is None or target is None else (subject, str(target))


def _access_review_subject(row: Row, _connection: Connection) -> tuple[str, str] | None:
    # Before submission there is no Contract: retain the review under its validated Use Case.
    contract_id = row.get("contract_id")
    if contract_id is not None:
        return "data_use_contract", str(contract_id)
    summary = row.get("summary")
    case_id = summary.get("use_case_id") if isinstance(summary, dict) else None
    return None if case_id is None else ("use_case", str(case_id))


def _via_parent(
    parent: str,
    link_column: str,
    parent_policy: Callable[[Row], tuple[str, str] | None],
) -> Resolver:
    def resolve(row: Row, connection: Connection) -> tuple[str, str] | None:
        link = row.get(link_column)
        if link is None:
            return None
        table: Table = Base.metadata.tables[parent]
        found = connection.execute(select(table).where(table.c.id == link)).mappings()
        parent_row = found.first()
        return None if parent_row is None else parent_policy(dict(parent_row))

    return resolve


def _comment_target(row: Row, _connection: Connection) -> tuple[str, str] | None:
    return polymorphic_target(row, "entity_type", "entity_id")


_USE_CASE_OF_CONTRACT = _via_parent(
    "use_case_activity",
    "use_case_activity_id",
    lambda activity: ("use_case", str(activity["use_case_id"])),
)
# Retain the exact governance Domain even if the Term or Glossary is later removed.
_DOMAIN_OF_TERM = _via_parent(
    "glossary",
    "glossary_id",
    lambda glossary: ("data_domain", str(glossary["domain_id"])),
)
_TERM_OF_REVISION = _via_parent(
    "business_term_revision",
    "revision_id",
    lambda parent: ("business_term", str(parent["business_term_id"])),
)
_TARGET_OF_COMMENT = _via_parent(
    "comments",
    "comment_id",
    lambda parent: polymorphic_target(parent, "entity_type", "entity_id"),
)

_OWNER_OF_CONVERSATION = _via_parent(
    "agent_conversation",
    "conversation_id",
    lambda parent: ("user", str(parent["owner_id"])),
)
_REQUESTER_OF_PHYSICAL_ANALYSIS = _via_parent(
    "physical_mapping_analysis",
    "analysis_id",
    lambda parent: ("user", str(parent["requester_id"])),
)

_IMMUTABLE = frozenset({"create"})

_DOMAIN_OF_RULE = _via_parent(
    "business_rule",
    "business_rule_id",
    lambda parent: ("data_domain", str(parent["data_domain_id"])),
)

_POLICIES: tuple[AuditModelPolicy, ...] = (
    AuditModelPolicy(
        "source_lineage_observation",
        Coverage.CHILD,
        _subject("data_asset", "source_system_id", "source_system:"),
    ),
    # Delegation configuration is retained under the canonical Source System audit history.
    AuditModelPolicy(
        "source_filter_group",
        Coverage.CHILD,
        _subject("data_asset", "source_system_id", "source_system:"),
    ),
    AuditModelPolicy(
        "source_filter_group_member",
        Coverage.CHILD,
        _subject("data_asset", "source_system_id", "source_system:"),
    ),
    AuditModelPolicy(
        "source_filter_group_policy",
        Coverage.CHILD,
        _subject("data_asset", "source_system_id", "source_system:"),
    ),
    # Private unfinished buffers and retry receipts are operational, not governance changes.
    AuditModelPolicy(
        "source_catalog_editor_draft",
        Coverage.EXCLUDED,
        reason="Private non-executable editor content; executable policy mutations are audited separately.",
    ),
    AuditModelPolicy(
        "source_catalog_mutation_receipt",
        Coverage.EXCLUDED,
        reason="Operational retry receipt for an already audited atomic policy mutation.",
    ),
    # Scan configuration is governed Source System history; name inventory is derived evidence.
    AuditModelPolicy(
        "source_scan_policy",
        Coverage.CHILD,
        _subject("data_asset", "source_system_id", "source_system:"),
    ),
    AuditModelPolicy(
        "source_scan_scope_rule",
        Coverage.CHILD,
        _subject("data_asset", "source_system_id", "source_system:"),
    ),
    AuditModelPolicy(
        "source_scan_domain_rule",
        Coverage.CHILD,
        _subject("data_asset", "source_system_id", "source_system:"),
    ),
    AuditModelPolicy(
        "source_discovered_container",
        Coverage.EXCLUDED,
        reason="Derived container inventory retained in operational scan history.",
    ),
    # Page evidence and scan-driven Asset changes belong to operational scan history.
    *(
        AuditModelPolicy(
            table,
            Coverage.EXCLUDED,
            reason="Private durable discovery evidence retained outside the audit log.",
        )
        for table in (
            "source_staged_discovery",
            "source_staged_population",
            "source_staged_page",
            "source_staged_observation",
            "source_staged_conflict",
            "source_staged_change",
            "source_staged_finalization_receipt",
            "source_staged_catalog_work",
            "unity_provider_quota",
            "unity_sql_extraction_phase",
            "unity_sql_extraction_checkpoint",
            "unity_databricks_audit_event",
            "unity_runtime_lineage_checkpoint",
            "unity_runtime_lineage_window",
            "source_scan_telemetry",
            "source_scan_operation",
            "source_scan_diagnostic",
            "source_scan_scope_history",
        )
    ),
    AuditModelPolicy(
        "source_scan_scope_display",
        Coverage.EXCLUDED,
        reason="Replaceable scan display snapshots; accepted staging receipts certify completeness.",
    ),
    AuditModelPolicy(
        "source_scan_submission",
        Coverage.EXCLUDED,
        reason="Requester attribution is retained in operational submission history, not semantic audit.",
    ),
    AuditModelPolicy(
        "branding_profile",
        Coverage.EXCLUDED,
        reason="Branding service records explicit configuration and activation events atomically.",
    ),
    AuditModelPolicy(
        "branding_asset",
        Coverage.EXCLUDED,
        reason="Vetted upload registry; branding service records lifecycle events without file contents.",
    ),
    # ---- user ----------------------------------------------------------------
    AuditModelPolicy("users", Coverage.AUDITED, _subject("user")),
    AuditModelPolicy(
        "external_agent",
        Coverage.AUDITED,
        _subject("user", prefix="external_agent:"),
        related=(_related("data_domain", "domain_id"),),
        data_domain_column="domain_id",
    ),
    AuditModelPolicy(
        "external_agent_token",
        Coverage.CHILD,
        _subject("user", "agent_id", "external_agent:"),
        redacted=_fs("token_hash", "token_prefix"),
    ),
    AuditModelPolicy(
        "user_domain_responsibility",
        Coverage.CHILD,
        _subject("data_domain", "domain_id"),
        related=(_related("user", "user_id"),),
        data_domain_column="domain_id",
    ),
    # ---- data_domain ---------------------------------------------------------
    AuditModelPolicy(
        "domain",
        Coverage.AUDITED,
        _subject("data_domain"),
        related=(_related("user", "functional_owner_id"),),
        data_domain_column="id",
    ),
    # ---- application_domain --------------------------------------------------
    AuditModelPolicy(
        "application_domain",
        Coverage.AUDITED,
        _subject("application_domain"),
        related=(
            _related("user", "application_domain_owner_id"),
            _related("application_domain", "parent_application_domain_id"),
        ),
        application_domain_column="id",
    ),
    AuditModelPolicy(
        "user_application_domain_responsibility",
        Coverage.CHILD,
        _subject("application_domain", "application_domain_id"),
        related=(_related("user", "user_id"),),
        application_domain_column="application_domain_id",
    ),
    # ---- data_product --------------------------------------------------------
    AuditModelPolicy(
        "data_product",
        Coverage.AUDITED,
        _subject("data_product"),
        related=(
            _related("user", "data_product_owner_id"),
            _related("data_domain", "domain_id"),
        ),
        reference=_fs("publication_proposal"),
        data_domain_column="domain_id",
    ),
    AuditModelPolicy(
        "data_product_family", Coverage.CHILD, _subject("data_product", "id")
    ),
    AuditModelPolicy(
        "data_product_asset",
        Coverage.CHILD,
        _subject("data_product", "data_product_id"),
        related=(_related("data_asset", "asset_id"),),
    ),
    AuditModelPolicy(
        "data_product_business_term",
        Coverage.CHILD,
        _subject("data_product", "data_product_id"),
        related=(_related("business_term", "business_term_id"),),
    ),
    AuditModelPolicy(
        "data_product_use_case",
        Coverage.CHILD,
        _subject("data_product", "data_product_id"),
        related=(_related("use_case", "use_case_id"),),
    ),
    AuditModelPolicy(
        "data_product_ownership_task",
        Coverage.CHILD,
        _subject("data_product", "data_product_id"),
        related=(_related("user", "data_product_owner_id"),),
        redacted=_fs("motivation"),
    ),
    AuditModelPolicy(
        "data_product_release",
        Coverage.SPECIALIZED,
        _subject("data_product", "data_product_id"),
        operations=_IMMUTABLE,
        reference=_fs(
            "original_submitted_yaml",
            "declaration_yaml",
            "declaration",
            "schema_snapshot",
            "resolved_references",
            "validation_report",
            "actor_snapshot",
        ),
        capture=_fs(
            "id",
            "data_product_id",
            "version",
            "declaration_sha256",
            "schema_snapshot_sha256",
            "schema_sha256",
            "channel",
            "actor_user_id",
            "actor_application_id",
            "actor_agent_id",
        ),
    ),
    AuditModelPolicy(
        "data_product_favorite",
        Coverage.EXCLUDED,
        reason="Personal bookmark of the signed-in user; it carries no governance meaning.",
    ),
    AuditModelPolicy(
        "product_compatibility_assessment",
        Coverage.EXCLUDED,
        reason="Operational scan findings retain their own exact-release and run evidence; Product health changes remain audited.",
    ),
    AuditModelPolicy(
        "data_product_review",
        Coverage.EXCLUDED,
        reason="Advisory worker progress and findings retain their own exact Product revision and evidence.",
    ),
    # ---- use_case ------------------------------------------------------------
    AuditModelPolicy(
        "use_case",
        Coverage.AUDITED,
        _subject("use_case"),
        related=(
            _related("user", "use_case_owner_id"),
            _related("data_domain", "domain_id"),
        ),
        redacted=_fs("strategic_justification"),
        data_domain_column="domain_id",
    ),
    AuditModelPolicy(
        "business_value", Coverage.CHILD, _subject("use_case", "use_case_id")
    ),
    # Activity edits belong to the audit history of their parent Use Case.
    AuditModelPolicy(
        "use_case_activity",
        Coverage.CHILD,
        _subject("use_case", "use_case_id"),
        related=(_related("user", "owner_override_id"),),
    ),
    AuditModelPolicy(
        "use_case_strategic_driver",
        Coverage.CHILD,
        _subject("use_case", "use_case_id"),
    ),
    AuditModelPolicy(
        "strategic_driver",
        Coverage.CHILD,
        _subject("use_case", "id", "strategic_driver:"),
    ),
    AuditModelPolicy(
        "use_case_business_term",
        Coverage.CHILD,
        _subject("use_case", "use_case_id"),
        related=(_related("business_term", "business_term_id"),),
    ),
    # ---- data_use_contract ---------------------------------------------------
    AuditModelPolicy(
        "data_use_contract",
        Coverage.AUDITED,
        _subject("data_use_contract"),
        related_resolver=_USE_CASE_OF_CONTRACT,
        redacted=_fs("unity_view_targets"),
    ),
    AuditModelPolicy(
        "data_use_contract_revision",
        Coverage.SPECIALIZED,
        _subject("data_use_contract", "data_use_contract_id"),
        reference=_fs("odcs_yaml", "odcs_document", "addendums", "request_context"),
        capture=_fs(
            "id",
            "data_use_contract_id",
            "revision_number",
            "revision_type",
            "revision_status",
            "content_hash",
            "created_by_user_id",
            "created_by_agent_id",
            "submitted_at",
            "approved_at",
        ),
    ),
    AuditModelPolicy(
        "data_use_contract_data_product",
        Coverage.CHILD,
        _subject("data_use_contract", "data_use_contract_id"),
        related=(
            _related("data_product", "data_product_id"),
            _related("user", "data_product_owner_id"),
        ),
        redacted=_fs("approval_comment"),
    ),
    AuditModelPolicy(
        "access_request_review",
        Coverage.CHILD,
        resolver=_access_review_subject,
        redacted=_fs("information", "summary", "request_key"),
    ),
    # ---- business_term -------------------------------------------------------
    AuditModelPolicy(
        "business_term",
        Coverage.AUDITED,
        _subject("business_term"),
        related_resolver=_DOMAIN_OF_TERM,
        related=(
            _related("glossary", "glossary_id"),
            _related("user", "business_term_owner_id"),
        ),
        reference=_fs("definition"),
    ),
    AuditModelPolicy(
        "business_term_revision",
        Coverage.SPECIALIZED,
        _subject("business_term", "business_term_id"),
        reference=_fs("definition", "change_reason"),
        capture=_fs(
            "id",
            "business_term_id",
            "revision_number",
            "name",
            "state",
            "created_by_id",
            "published_by_id",
            "published_at",
        ),
    ),
    AuditModelPolicy(
        "business_term_revision_property",
        Coverage.SPECIALIZED,
        resolver=_TERM_OF_REVISION,
        reference=_fs("value"),
        capture=_fs("id", "revision_id", "ordinal", "name"),
    ),
    AuditModelPolicy(
        "business_term_relationship",
        Coverage.CHILD,
        _subject("business_term", "subject_term_id"),
        related=(
            _related("business_term", "object_term_id"),
            _related("glossary", "owning_glossary_id"),
        ),
    ),
    AuditModelPolicy(
        "business_term_asset_mapping",
        Coverage.CHILD,
        _subject("business_term", "business_term_id"),
        related=(_related("data_asset", "asset_id"),),
    ),
    # Rule snapshots roll up to their governance Domain without expanding the canonical subject vocabulary.
    AuditModelPolicy(
        "business_rule",
        Coverage.SPECIALIZED,
        _subject("data_domain", "data_domain_id"),
        related=(_related("user", "created_by_id"),),
        capture=_fs(
            "id",
            "rule_key",
            "version",
            "previous_version_id",
            "data_domain_id",
            "owner_id",
            "steward_id",
            "created_by_id",
            "status",
            "severity",
            "rule_type",
        ),
        data_domain_column="data_domain_id",
        reason="Complete immutable Rule content remains in its version row; governance receipts reference that snapshot.",
    ),
    AuditModelPolicy(
        "business_rule_logical_entity",
        Coverage.CHILD,
        resolver=_DOMAIN_OF_RULE,
        reason="Version-specific applicability is audited under the Rule's governance Domain.",
    ),
    AuditModelPolicy(
        "business_rule_logical_attribute",
        Coverage.CHILD,
        resolver=_DOMAIN_OF_RULE,
        reason="Version-specific applicability is audited under the Rule's governance Domain.",
    ),
    AuditModelPolicy(
        "business_rule_data_quality_check",
        Coverage.CHILD,
        resolver=_DOMAIN_OF_RULE,
        related=(_related("data_quality", "data_quality_check_id"),),
        reason="Explicit Check evidence mappings are audited under the Rule's governance Domain.",
    ),
    # Logical imports and model deletion write atomic business receipts under the assigned domains.
    AuditModelPolicy(
        "logical_data_model",
        Coverage.EXCLUDED,
        reason="Logical contents are covered by atomic Logical Data Model import and deletion business receipts.",
    ),
    AuditModelPolicy(
        "logical_entity",
        Coverage.EXCLUDED,
        reason="Logical contents are covered by atomic Logical Data Model import and deletion business receipts.",
    ),
    AuditModelPolicy(
        "logical_attribute",
        Coverage.EXCLUDED,
        reason="Logical contents are covered by atomic Logical Data Model import and deletion business receipts.",
    ),
    AuditModelPolicy(
        "logical_data_type",
        Coverage.EXCLUDED,
        reason="Logical contents are covered by atomic Logical Data Model import and deletion business receipts.",
    ),
    AuditModelPolicy(
        "logical_relationship",
        Coverage.EXCLUDED,
        reason="Logical contents are covered by atomic Logical Data Model import and deletion business receipts.",
    ),
    AuditModelPolicy(
        "logical_relationship_attribute_pair",
        Coverage.EXCLUDED,
        reason="Logical contents are covered by atomic Logical Data Model import and deletion business receipts.",
    ),
    AuditModelPolicy(
        "logical_data_model_relationship",
        Coverage.EXCLUDED,
        reason="Logical contents are covered by the atomic Logical Data Model import business receipt; no independent write endpoints exist.",
    ),
    AuditModelPolicy(
        "business_object_logical_entity_mapping",
        Coverage.EXCLUDED,
        reason="Logical contents are covered by the atomic Logical Data Model import business receipt; no independent write endpoints exist.",
    ),
    AuditModelPolicy(
        "business_attribute_logical_attribute_mapping",
        Coverage.EXCLUDED,
        reason="Logical contents are covered by the atomic Logical Data Model import business receipt; no independent write endpoints exist.",
    ),
    AuditModelPolicy(
        "logical_entity_asset_mapping",
        Coverage.EXCLUDED,
        reason="Logical contents are covered by the atomic Logical Data Model import business receipt; no independent write endpoints exist.",
    ),
    AuditModelPolicy(
        "logical_attribute_asset_mapping",
        Coverage.EXCLUDED,
        reason="Logical contents are covered by the atomic Logical Data Model import business receipt; no independent write endpoints exist.",
    ),
    # ---- glossary ------------------------------------------------------------
    AuditModelPolicy(
        "glossary",
        Coverage.AUDITED,
        _subject("glossary"),
        related=(
            _related("data_domain", "domain_id"),
            _related("user", "glossary_owner_id"),
            _related("glossary", "glossary_parent_id"),
        ),
        data_domain_column="domain_id",
    ),
    AuditModelPolicy(
        "relationship_type", Coverage.CHILD, _subject("glossary", "glossary_id")
    ),
    AuditModelPolicy(
        "taxonomy_source_mapping",
        Coverage.CHILD,
        _subject("glossary", "glossary_id"),
        related=(_related("business_term", "term_id"),),
    ),
    # Mapper proposals and decisions are governed under the owning Glossary.
    AuditModelPolicy(
        "physical_mapping_analysis",
        Coverage.CHILD,
        _subject("user", "requester_id"),
        related=(_related("data_asset", "asset_id"),),
        capture=_fs(
            "id",
            "logical_model_id",
            "asset_id",
            "requester_id",
            "status",
            "failure_code",
        ),
    ),
    AuditModelPolicy(
        "physical_mapping_suggestion",
        Coverage.CHILD,
        resolver=_REQUESTER_OF_PHYSICAL_ANALYSIS,
        related=(_related("data_asset", "asset_id"),),
        capture=_fs(
            "id",
            "analysis_id",
            "logical_entity_id",
            "logical_attribute_id",
            "asset_id",
            "status",
            "reviewer_id",
            "decided_at",
        ),
    ),
    AuditModelPolicy(
        "collection_mapping_analysis",
        Coverage.CHILD,
        _subject("glossary", "glossary_id"),
        capture=_fs(
            "id",
            "glossary_id",
            "logical_model_id",
            "requester_id",
            "status",
            "failure_code",
        ),
    ),
    AuditModelPolicy(
        "collection_mapping_suggestion",
        Coverage.CHILD,
        _subject("glossary", "glossary_id"),
        related=(_related("business_term", "business_term_id"),),
        capture=_fs(
            "id",
            "analysis_id",
            "business_term_id",
            "logical_entity_id",
            "logical_attribute_id",
            "status",
            "reviewer_id",
            "decided_at",
        ),
    ),
    AuditModelPolicy(
        "ai_mapping_analysis",
        Coverage.CHILD,
        _subject("glossary", "glossary_id"),
        related=(_related("data_asset", "asset_id"),),
        capture=_fs(
            "id", "glossary_id", "asset_id", "requester_id", "status", "failure_code"
        ),
    ),
    AuditModelPolicy(
        "ai_mapping_suggestion",
        Coverage.CHILD,
        _subject("glossary", "glossary_id"),
        related=(
            _related("business_term", "business_term_id"),
            _related("data_asset", "asset_id"),
        ),
        capture=_fs(
            "id",
            "analysis_id",
            "business_term_id",
            "asset_id",
            "status",
            "reviewer_id",
            "decided_at",
        ),
    ),
    AuditModelPolicy(
        "glossary_excel_import",
        Coverage.CHILD,
        _subject("glossary", "glossary_id"),
        redacted=_fs("filename", "summary", "result"),
    ),
    AuditModelPolicy(
        "glossary_excel_import_row",
        Coverage.EXCLUDED,
        reason="Staged spreadsheet rows are bulk working data; the import and each "
        "created Business Term carry the audit evidence.",
    ),
    # ---- data_asset ----------------------------------------------------------
    AuditModelPolicy(
        "asset",
        Coverage.AUDITED,
        _subject("data_asset"),
        related=(_related("user", "data_owner_id"),),
        # Provider JSON may contain restricted SQL definitions; receipts retain the fact of change only.
        redacted=_fs("metadata_json"),
    ),
    AuditModelPolicy(
        "asset_attribute_value",
        Coverage.CHILD,
        _subject("data_asset", "asset_id"),
        compact=True,
    ),
    AuditModelPolicy(
        "asset_relationship",
        Coverage.CHILD,
        _subject("data_asset", "source_asset_id"),
        related=(_related("data_asset", "target_asset_id"),),
        compact=True,
    ),
    AuditModelPolicy(
        "asset_type", Coverage.CHILD, _subject("data_asset", "id", "asset_type:")
    ),
    AuditModelPolicy(
        "asset_attribute_type",
        Coverage.CHILD,
        _subject("data_asset", "asset_type_id", "asset_type:"),
    ),
    AuditModelPolicy(
        "asset_relationship_type",
        Coverage.CHILD,
        _subject("data_asset", "id", "asset_relationship_type:"),
    ),
    AuditModelPolicy(
        "asset_relationship_type_constraint",
        Coverage.CHILD,
        _subject("data_asset", "relationship_type_id", "asset_relationship_type:"),
    ),
    AuditModelPolicy(
        "source_system",
        Coverage.AUDITED,
        _subject("data_asset", prefix="source_system:"),
        related=(
            _related("user", "application_owner_id"),
            _related("data_domain", "data_domain_id"),
            _related("application_domain", "application_domain_id"),
        ),
        data_domain_column="data_domain_id",
        application_domain_column="application_domain_id",
    ),
    AuditModelPolicy(
        "source_system_connection",
        Coverage.CHILD,
        _subject("data_asset", "source_system_id", "source_system:"),
        redacted=_fs(
            "username",
            "encrypted_password",
            "connection_options_json",
            "last_connection_test_message",
        ),
    ),
    AuditModelPolicy(
        "marketplace_catalog_assignment",
        Coverage.CHILD,
        _subject("data_asset", "source_system_id", "source_system:"),
        related=(_related("data_domain", "domain_id"),),
        redacted=_fs("connection_identity"),
    ),
    AuditModelPolicy(
        "source_system_sync_run",
        Coverage.EXCLUDED,
        reason="Operational scan history, including enqueue, progress, recovery and completion; scans create no audit records.",
    ),
    AuditModelPolicy(
        "unity_lineage_schedule",
        Coverage.CHILD,
        _subject("data_asset", "source_system_id", "source_system:"),
    ),
    AuditModelPolicy(
        "source_system_sync_schedule",
        Coverage.CHILD,
        _subject("data_asset", "source_system_id", "source_system:"),
    ),
    AuditModelPolicy(
        "lineage_source_scope",
        Coverage.CHILD,
        _subject("data_asset", "source_system_id", "source_system:"),
        related=(_related("application_domain", "application_domain_id"),),
        application_domain_column="application_domain_id",
    ),
    # ---- critical_data_element -----------------------------------------------
    AuditModelPolicy(
        "critical_data_elements",
        Coverage.AUDITED,
        _subject("critical_data_element"),
        related=(
            _related("business_term", "business_term_id"),
            _related("data_domain", "data_domain_id"),
            _related("user", "owner_id"),
            _related("user", "steward_id"),
        ),
        redacted=_fs("justification", "business_impact"),
        data_domain_column="data_domain_id",
    ),
    # ---- data_issue ----------------------------------------------------------
    AuditModelPolicy(
        "data_issue",
        Coverage.AUDITED,
        _subject("data_issue"),
        related=(
            _related("data_domain", "data_domain_id"),
            _related("user", "owner_id"),
            _related("data_issue", "duplicate_of_id"),
        ),
        data_domain_column="data_domain_id",
    ),
    AuditModelPolicy(
        "data_issue_action",
        Coverage.CHILD,
        _subject("data_issue", "issue_id"),
        related=(
            _related("user", "assigned_to_id"),
            _related("application_domain", "application_domain_id"),
        ),
        redacted=_fs(
            "title",
            "description",
            "completion_summary",
            "cancellation_reason",
            "assigned_team_name",
        ),
        application_domain_column="application_domain_id",
    ),
    AuditModelPolicy(
        "data_issue_evidence",
        Coverage.CHILD,
        _subject("data_issue", "issue_id"),
        capture=_fs("id", "issue_id", "action_id", "evidence_type", "submitted_by"),
    ),
    AuditModelPolicy(
        "data_issue_external_link",
        Coverage.CHILD,
        _subject("data_issue", "issue_id"),
        redacted=_fs("url", "sync_metadata"),
    ),
    AuditModelPolicy(
        "data_issue_subject",
        Coverage.CHILD,
        _subject("data_issue", "issue_id"),
        related=(
            _related("data_asset", "asset_id"),
            _related("data_product", "data_product_id"),
            _related("business_term", "business_term_id"),
            _related("glossary", "glossary_id"),
            _related("data_domain", "data_domain_id"),
            _related("application_domain", "application_domain_id"),
            _related("data_asset", "source_system_id", "source_system:"),
            _related("use_case", "use_case_id"),
            _related("data_use_contract", "data_use_contract_id"),
        ),
    ),
    AuditModelPolicy(
        "data_issue_revision",
        Coverage.SPECIALIZED,
        _subject("data_issue", "issue_id"),
        operations=_IMMUTABLE,
        reference=_fs("snapshot", "reason"),
        capture=_fs(
            "id", "issue_id", "revision_number", "status", "change_type", "event_id"
        ),
    ),
    AuditModelPolicy(
        "data_issue_event",
        Coverage.EXCLUDED,
        reason="Specialized append-only Data Issue event history with its own guards.",
    ),
    AuditModelPolicy(
        "data_issue_quality_condition",
        Coverage.EXCLUDED,
        reason="Derived de-duplication key for automatic issues; the opened Data Issue "
        "and the Data Quality Check are audited.",
    ),
    AuditModelPolicy(
        "data_issue_quality_occurrence",
        Coverage.EXCLUDED,
        reason="Derived link between a quality result and an issue; high volume.",
    ),
    # ---- data_quality --------------------------------------------------------
    AuditModelPolicy(
        "data_quality_check",
        Coverage.AUDITED,
        _subject("data_quality"),
        related=(_related("data_asset", "asset_id"),),
        redacted=_fs("external_url", "definition"),
    ),
    AuditModelPolicy(
        "data_quality_assessment",
        Coverage.EXCLUDED,
        reason="Derived score recomputed from results; not a governance decision.",
    ),
    AuditModelPolicy(
        "data_quality_execution",
        Coverage.EXCLUDED,
        reason="Technical execution history is retained in its own tables.",
    ),
    AuditModelPolicy(
        "data_quality_result",
        Coverage.EXCLUDED,
        reason="High-volume technical measurements retained in the result history.",
    ),
    # ---- classification ------------------------------------------------------
    AuditModelPolicy(
        "classifications",
        Coverage.MAINTENANCE,
        _subject("classification"),
        reason="Fixed reference levels changed only by trusted maintenance.",
    ),
    AuditModelPolicy(
        "classification_assignments",
        Coverage.CHILD,
        _subject("classification", "classification_id"),
        target=("target_type", "target_id"),
    ),
    # ---- tag -----------------------------------------------------------------
    AuditModelPolicy("tags", Coverage.AUDITED, _subject("tag")),
    AuditModelPolicy(
        "tag_assignments",
        Coverage.CHILD,
        _subject("tag", "tag_id"),
        target=("entity_type", "entity_id"),
    ),
    # ---- comments (belong to the commented subject) --------------------------
    AuditModelPolicy(
        "comments",
        Coverage.SPECIALIZED,
        resolver=_comment_target,
        reference=_fs("body"),
        redacted=_fs("deletion_reason", "creation_key_hash", "creation_payload_hash"),
    ),
    AuditModelPolicy(
        "comment_revisions",
        Coverage.SPECIALIZED,
        resolver=_TARGET_OF_COMMENT,
        operations=_IMMUTABLE,
        reference=_fs("body"),
    ),
    # ---- activity ------------------------------------------------------------
    AuditModelPolicy(
        "marketplace_activity",
        Coverage.CHILD,
        _subject("user", "user_id"),
    ),
    AuditModelPolicy(
        "domain_feature_scope",
        Coverage.EXCLUDED,
        reason="The settings service records effective before/after values atomically, including defaults after override deletion.",
    ),
    AuditModelPolicy(
        "application_feature_scope",
        Coverage.EXCLUDED,
        reason="The settings service records the administrator and effective global switches atomically.",
    ),
    # ---- private, derived or operational data --------------------------------
    # Private assistant records stay auditable as ownership and lifecycle events, but
    # their prompts, answers and payloads are never retained centrally.
    AuditModelPolicy(
        "agent_conversation",
        Coverage.CHILD,
        _subject("user", "owner_id"),
        capture=_fs("id", "owner_id"),
    ),
    AuditModelPolicy(
        "agent_message",
        Coverage.CHILD,
        resolver=_OWNER_OF_CONVERSATION,
        capture=_fs("id", "conversation_id", "status"),
    ),
    AuditModelPolicy(
        "assistant_investigation",
        Coverage.CHILD,
        _subject("user", "owner_id"),
        capture=_fs("id", "owner_id", "assistant_kind"),
    ),
    AuditModelPolicy(
        "assistant_investigation_evidence",
        Coverage.CHILD,
        _subject("user", "owner_id"),
        capture=_fs("id", "owner_id", "investigation_id"),
    ),
    AuditModelPolicy(
        "assistant_investigation_finding_set",
        Coverage.CHILD,
        _subject("user", "owner_id"),
        capture=_fs("id", "owner_id", "investigation_id"),
    ),
    AuditModelPolicy(
        "agent_generation_capacity",
        Coverage.EXCLUDED,
        reason="Operational rate-limit bookkeeping.",
    ),
    AuditModelPolicy(
        "agent_generation_lease",
        Coverage.EXCLUDED,
        reason="Operational lease bookkeeping.",
    ),
    AuditModelPolicy(
        "mcp_use_case_request",
        Coverage.EXCLUDED,
        reason="Content-free mutation retry references; the Use Case and invocation are audited atomically.",
    ),
    AuditModelPolicy(
        "application_product_creation",
        Coverage.EXCLUDED,
        reason="Operational creation retry receipt; the Product, human ownership task and publication are audited separately.",
    ),
    AuditModelPolicy(
        "application_catalog_scan_request",
        Coverage.EXCLUDED,
        reason="Operational scan submission and readiness receipt; scans create no audit records.",
    ),
    AuditModelPolicy(
        "mcp_invocation",
        Coverage.EXCLUDED,
        reason="Read receipts with their own audit trail in the MCP invocation log.",
    ),
    AuditModelPolicy(
        "oidc_flow",
        Coverage.EXCLUDED,
        reason="Short-lived login state containing authorization secrets.",
    ),
    AuditModelPolicy(
        "semantic_index_job",
        Coverage.EXCLUDED,
        reason="Derived search-index work queue.",
    ),
    AuditModelPolicy(
        "semantic_index_record",
        Coverage.EXCLUDED,
        reason="Derived search-index content.",
    ),
    AuditModelPolicy(
        "semantic_model_registry",
        Coverage.EXCLUDED,
        reason="Derived embedding-model bookkeeping for the search index.",
    ),
    AuditModelPolicy(
        "semantic_worker_heartbeat",
        Coverage.EXCLUDED,
        reason="Operational worker liveness.",
    ),
    AuditModelPolicy(
        "asset_history",
        Coverage.EXCLUDED,
        reason="Immutable Asset semantic snapshots have their own guarded store; never duplicate snapshot content into audit receipts.",
    ),
    AuditModelPolicy(
        "audit_record",
        Coverage.EXCLUDED,
        reason="The audit store itself; append-only guards protect it.",
    ),
    AuditModelPolicy(
        "audit_record_subject",
        Coverage.EXCLUDED,
        reason="The audit store's subject index; append-only guards protect it.",
    ),
)

COVERAGE: dict[str, AuditModelPolicy] = {p.table: p for p in _POLICIES}
assert len(COVERAGE) == len(_POLICIES), "Duplicate audit coverage declaration"
for _policy in _POLICIES:
    assert _policy.coverage is Coverage.EXCLUDED or (
        _policy.subject is not None or _policy.resolver is not None
    ), _policy.table
    assert _policy.coverage is not Coverage.EXCLUDED or _policy.reason, _policy.table


def _derive_field_policies() -> None:
    # Registry entries supply retention rules for models without a Phase 1 policy, so
    # there is one place to review which values each model may retain centrally.
    for policy in _POLICIES:
        if policy.coverage is Coverage.EXCLUDED or policy.table in FIELD_POLICIES:
            continue
        fields: dict[str, FieldPolicy] = {}
        if policy.capture is not None:
            fields.update(dict.fromkeys(policy.capture, FieldPolicy.CAPTURE))
        fields.update(dict.fromkeys(policy.redacted, FieldPolicy.REDACT))
        fields.update(dict.fromkeys(policy.reference, FieldPolicy.REFERENCE_ONLY))
        FIELD_POLICIES[policy.table] = ModelFieldPolicy(
            model=policy.table,
            subject_type=policy.subject.type if policy.subject else "business_term",
            default=FieldPolicy.REDACT
            if policy.capture is not None
            else FieldPolicy.CAPTURE,
            fields=fields,
        )


_derive_field_policies()


def covered_tables() -> frozenset[str]:
    return frozenset(p.table for p in _POLICIES if p.coverage is not Coverage.EXCLUDED)


def unclassified_tables() -> list[str]:
    """Mapped tables lacking an explicit decision; the registry test requires none."""
    return sorted(set(Base.metadata.tables) - set(COVERAGE))
