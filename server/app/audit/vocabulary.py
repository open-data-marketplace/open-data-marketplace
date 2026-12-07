"""Controlled vocabularies shared by audit storage, writers and read contracts.

Keeping these lists in one place means a new subject, operation or category is a
deliberate, reviewed change rather than a free-text value supplied by a caller.
"""

from typing import Literal, get_args

# Logical categories a governance reviewer searches by. They are not physical tables:
# several tables (for example Use Case strategy and business-value rows) share one subject.
AUDIT_SUBJECT_TYPES = (
    "user",
    "data_domain",
    "application_domain",
    "data_product",
    "use_case",
    "data_use_contract",
    "business_term",
    "glossary",
    "data_asset",
    "critical_data_element",
    "data_issue",
    "data_quality",
    "classification",
    "tag",
)
AuditSubjectType = Literal[
    "user",
    "data_domain",
    "application_domain",
    "data_product",
    "use_case",
    "data_use_contract",
    "business_term",
    "glossary",
    "data_asset",
    "critical_data_element",
    "data_issue",
    "data_quality",
    "classification",
    "tag",
]

# How an event relates to a subject: the one subject the event is mainly about, a
# subject that gave context, or a subject whose state was changed as a side effect.
AUDIT_SUBJECT_RELATIONSHIPS = ("primary", "related", "affected")
AuditSubjectRelationship = Literal["primary", "related", "affected"]

# Kind of history an event belongs to; kept apart from the operation name.
AUDIT_EVENT_CATEGORIES = ("mutation", "business", "security", "operational")
AuditEventCategory = Literal["mutation", "business", "security", "operational"]

# CRUD operations from the original receipts plus domain-specific governance events.
AUDIT_OPERATIONS = (
    "create",
    "update",
    "delete",
    "import",
    "publish",
    "approve",
    "reject",
    "assign",
    "unassign",
    "enable",
    "disable",
    "revoke",
    "restore",
    # Security events: a sign-in or credential check, and an authorization decision.
    "authenticate",
    "authorize",
)
AuditOperation = Literal[
    "create",
    "update",
    "delete",
    "import",
    "publish",
    "approve",
    "reject",
    "assign",
    "unassign",
    "enable",
    "disable",
    "revoke",
    "restore",
    "authenticate",
    "authorize",
]

AUDIT_OUTCOMES = ("success", "failure", "denied")
AuditOutcome = Literal["success", "failure", "denied"]

# Where the change entered Marketplace.
AUDIT_SOURCES = ("api", "mcp", "import", "worker", "system", "assistant")
AuditSource = Literal["api", "mcp", "import", "worker", "system", "assistant"]

# Version written by the central writer. Receipts without a version predate it.
CURRENT_AUDIT_SCHEMA_VERSION = 2
LEGACY_AUDIT_SCHEMA_VERSION = 1

# Guard against the Literal aliases drifting from the tuples used for DB constraints.
assert get_args(AuditSubjectType) == AUDIT_SUBJECT_TYPES
assert get_args(AuditSubjectRelationship) == AUDIT_SUBJECT_RELATIONSHIPS
assert get_args(AuditEventCategory) == AUDIT_EVENT_CATEGORIES
assert get_args(AuditOperation) == AUDIT_OPERATIONS
assert get_args(AuditOutcome) == AUDIT_OUTCOMES
assert get_args(AuditSource) == AUDIT_SOURCES
