"""Reviewed contribution subjects and operations for the five Data Domain groups."""

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType


class ContributionGroup(StrEnum):
    # Stable values match the existing feature-scope columns; labels remain a presentation concern.
    CATALOGUE_FOUNDATION = "catalogue_foundation"
    GLOSSARY_BUSINESS_TERMS = "glossary_business_terms"
    DELIVERY_CONSUMPTION = "delivery_consumption"
    BUSINESS_LOGICAL_MODELLING = "business_logical_modelling"
    QUALITY_REMEDIATION = "quality_remediation"


class ContributionAction(StrEnum):
    # Actions describe business effects, never HTTP methods: a POST may be a read-only validation.
    READ = "read"
    VALIDATE = "validate"
    CREATE = "create"
    EDIT = "edit"
    PUBLISH = "publish"
    NEW_VERSION = "new_version"
    IMPORT = "import"
    RELATIONSHIPS = "relationships"
    OWNERSHIP = "ownership"
    DELETE = "delete"
    ARCHIVE = "archive"
    RETIRE = "retire"
    RESTORE = "restore"
    APPROVE = "approve"
    TRANSITION = "transition"
    INGEST = "ingest"
    MATERIALIZE = "materialize"
    GENERATE = "generate"
    CANCEL = "cancel"
    REJECT = "reject"
    DECLINE = "decline"
    DISCARD_DRAFT = "discard_draft"


class ContributionSubject(StrEnum):
    # Shared physical models deliberately have separate business subjects where their groups differ.
    GLOSSARY = "glossary"
    COLLECTION = "collection"
    BUSINESS_TERM = "business_term"
    BUSINESS_OBJECT = "business_object"
    BUSINESS_ATTRIBUTE = "business_attribute"
    DATA_ASSET = "data_asset"
    ASSET_LINEAGE = "asset_lineage"
    TERM_ASSET_MAPPING = "term_asset_mapping"
    BUSINESS_OBJECT_ASSET_MAPPING = "business_object_asset_mapping"
    BUSINESS_ATTRIBUTE_ASSET_MAPPING = "business_attribute_asset_mapping"
    LOGICAL_DATA_MODEL = "logical_data_model"
    LOGICAL_MAPPING = "logical_mapping"
    DATA_QUALITY_CHECK = "data_quality_check"
    DATA_QUALITY_EXECUTION = "data_quality_execution"
    DATA_ISSUE = "data_issue"
    DATA_PRODUCT = "data_product"
    USE_CASE = "use_case"
    BUSINESS_VALUE = "business_value"
    DATA_USE_CONTRACT = "data_use_contract"
    CONTRACT_APPROVAL = "contract_approval"
    BUSINESS_RULE = "business_rule"
    CRITICAL_DATA_ELEMENT = "critical_data_element"
    TAG_ASSIGNMENT = "tag_assignment"
    CLASSIFICATION_ASSIGNMENT = "classification_assignment"
    CATALOG_SCAN = "catalog_scan"
    SCAN_POLICY = "scan_policy"
    CATALOG_EDITOR_DRAFT = "catalog_editor_draft"


@dataclass(frozen=True)
class ContributionRule:
    # Only reviewed actions exist; unsupported combinations are programming errors, not implicit grants.
    group: ContributionGroup
    writes: frozenset[ContributionAction]
    safe_stops: frozenset[ContributionAction] = frozenset()
    allows_without_data_domain: bool = False


A = ContributionAction
G = ContributionGroup
S = ContributionSubject


def _rule(
    group: G, *writes: A, safe_stops: tuple[A, ...] = (), unassigned: bool = False
) -> ContributionRule:
    # Safe stops are stated per subject and still require the caller's existing authorization.
    return ContributionRule(group, frozenset(writes), frozenset(safe_stops), unassigned)


# This is an operation inventory, not a route registry or a declaration of new product features.
CONTRIBUTION_RULES = MappingProxyType(
    {
        S.GLOSSARY: _rule(
            G.GLOSSARY_BUSINESS_TERMS,
            A.CREATE,
            A.EDIT,
            A.DELETE,
            A.RELATIONSHIPS,
            A.IMPORT,
            A.GENERATE,
        ),
        S.COLLECTION: _rule(
            G.BUSINESS_LOGICAL_MODELLING,
            A.CREATE,
            A.EDIT,
            A.DELETE,
            A.RELATIONSHIPS,
            A.IMPORT,
            A.GENERATE,
        ),
        S.BUSINESS_TERM: _rule(
            G.GLOSSARY_BUSINESS_TERMS,
            A.CREATE,
            A.EDIT,
            A.PUBLISH,
            A.ARCHIVE,
            A.RESTORE,
            A.RELATIONSHIPS,
            A.IMPORT,
            A.GENERATE,
            A.DISCARD_DRAFT,
        ),
        S.BUSINESS_OBJECT: _rule(
            G.BUSINESS_LOGICAL_MODELLING,
            A.CREATE,
            A.DELETE,
            A.EDIT,
            A.PUBLISH,
            A.ARCHIVE,
            A.RESTORE,
            A.RELATIONSHIPS,
            A.IMPORT,
            A.GENERATE,
            A.DISCARD_DRAFT,
        ),
        S.BUSINESS_ATTRIBUTE: _rule(
            G.BUSINESS_LOGICAL_MODELLING,
            A.CREATE,
            A.DELETE,
            A.EDIT,
            A.PUBLISH,
            A.ARCHIVE,
            A.RESTORE,
            A.RELATIONSHIPS,
            A.IMPORT,
            A.GENERATE,
            A.DISCARD_DRAFT,
        ),
        S.DATA_ASSET: _rule(
            G.CATALOGUE_FOUNDATION,
            A.CREATE,
            A.EDIT,
            A.DELETE,
            A.OWNERSHIP,
            A.RELATIONSHIPS,
            A.IMPORT,
            unassigned=True,
        ),
        S.ASSET_LINEAGE: _rule(
            G.CATALOGUE_FOUNDATION, A.CREATE, A.IMPORT, unassigned=True
        ),
        S.TERM_ASSET_MAPPING: _rule(
            G.GLOSSARY_BUSINESS_TERMS,
            A.RELATIONSHIPS,
            A.GENERATE,
            A.APPROVE,
            safe_stops=(A.DECLINE,),
        ),
        S.BUSINESS_OBJECT_ASSET_MAPPING: _rule(
            G.BUSINESS_LOGICAL_MODELLING,
            A.RELATIONSHIPS,
            A.GENERATE,
            A.APPROVE,
            safe_stops=(A.DECLINE,),
        ),
        S.BUSINESS_ATTRIBUTE_ASSET_MAPPING: _rule(
            G.BUSINESS_LOGICAL_MODELLING,
            A.RELATIONSHIPS,
            A.GENERATE,
            A.APPROVE,
            safe_stops=(A.DECLINE,),
        ),
        S.LOGICAL_DATA_MODEL: _rule(
            G.BUSINESS_LOGICAL_MODELLING, A.IMPORT, A.DELETE, unassigned=True
        ),
        S.LOGICAL_MAPPING: _rule(
            G.BUSINESS_LOGICAL_MODELLING,
            A.RELATIONSHIPS,
            A.GENERATE,
            A.APPROVE,
            safe_stops=(A.DECLINE,),
            unassigned=True,
        ),
        S.DATA_QUALITY_CHECK: _rule(
            G.QUALITY_REMEDIATION,
            A.CREATE,
            A.EDIT,
            A.DELETE,
            A.RELATIONSHIPS,
            unassigned=True,
        ),
        S.DATA_QUALITY_EXECUTION: _rule(
            G.QUALITY_REMEDIATION, A.INGEST, A.EDIT, unassigned=True
        ),
        S.DATA_ISSUE: _rule(
            G.QUALITY_REMEDIATION,
            A.CREATE,
            A.EDIT,
            A.RELATIONSHIPS,
            A.TRANSITION,
            A.GENERATE,
        ),
        S.DATA_PRODUCT: _rule(
            G.DELIVERY_CONSUMPTION,
            A.CREATE,
            A.EDIT,
            A.PUBLISH,
            A.NEW_VERSION,
            A.OWNERSHIP,
            A.RELATIONSHIPS,
            A.DELETE,
        ),
        S.USE_CASE: _rule(
            G.DELIVERY_CONSUMPTION, A.CREATE, A.EDIT, A.RELATIONSHIPS, A.GENERATE
        ),
        S.BUSINESS_VALUE: _rule(
            G.DELIVERY_CONSUMPTION, A.CREATE, A.EDIT, A.DELETE, A.GENERATE
        ),
        S.DATA_USE_CONTRACT: _rule(
            G.DELIVERY_CONSUMPTION, A.CREATE, A.EDIT, A.NEW_VERSION, A.DELETE
        ),
        S.CONTRACT_APPROVAL: _rule(
            G.DELIVERY_CONSUMPTION,
            A.APPROVE,
            A.EDIT,
            A.NEW_VERSION,
            safe_stops=(A.REJECT,),
        ),
        S.BUSINESS_RULE: _rule(
            G.QUALITY_REMEDIATION, A.CREATE, A.NEW_VERSION, A.RELATIONSHIPS, A.DELETE
        ),
        S.CRITICAL_DATA_ELEMENT: _rule(
            G.BUSINESS_LOGICAL_MODELLING,
            A.CREATE,
            A.EDIT,
            A.APPROVE,
            A.RETIRE,
            A.RESTORE,
            unassigned=True,
        ),
        S.TAG_ASSIGNMENT: _rule(
            G.CATALOGUE_FOUNDATION, A.RELATIONSHIPS, unassigned=True
        ),
        S.CLASSIFICATION_ASSIGNMENT: _rule(
            G.CATALOGUE_FOUNDATION, A.RELATIONSHIPS, unassigned=True
        ),
        S.CATALOG_SCAN: _rule(
            G.CATALOGUE_FOUNDATION,
            A.MATERIALIZE,
            safe_stops=(A.CANCEL,),
            unassigned=True,
        ),
        S.SCAN_POLICY: _rule(
            G.CATALOGUE_FOUNDATION,
            A.CREATE,
            A.DELETE,
            A.EDIT,
            A.PUBLISH,
            A.DISCARD_DRAFT,
            unassigned=True,
        ),
        S.CATALOG_EDITOR_DRAFT: _rule(
            G.CATALOGUE_FOUNDATION,
            A.EDIT,
            safe_stops=(A.DISCARD_DRAFT,),
            unassigned=True,
        ),
    }
)
