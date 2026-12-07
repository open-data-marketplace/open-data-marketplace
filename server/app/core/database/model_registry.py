"""Register all ORM models on the single shared metadata for startup and Alembic."""

from app.activity.model import MarketplaceActivity
from app.agent.model import (
    AgentConversation,
    AgentGenerationCapacity,
    AgentGenerationLease,
    AgentMessage,
)
from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.assets.history_model import AssetHistory
from app.assets.lineage_access import LineageSourceScope
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetRelationshipTypeConstraint,
    AssetType,
)
from app.audit.model import AuditRecord, AuditRecordSubject
from app.branding.model import BrandingAsset, BrandingProfile
from app.business_rules.model import (
    BusinessRule,
    BusinessRuleDataQualityCheck,
    BusinessRuleLogicalAttribute,
    BusinessRuleLogicalEntity,
)
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.business_values.model import BusinessValue
from app.classifications.model import Classification, ClassificationAssignment
from app.comments.models import Comment, CommentRevision
from app.critical_data_elements.model import CriticalDataElement
from app.data_issues.model import (
    DataIssue,
    DataIssueAction,
    DataIssueEvent,
    DataIssueEvidence,
    DataIssueExternalLink,
    DataIssueQualityCondition,
    DataIssueQualityOccurrence,
    DataIssueRevision,
    DataIssueSubject,
)
from app.data_products.compatibility_model import ProductCompatibilityAssessment
from app.data_products.favorite_model import DataProductFavorite
from app.data_products.model import (
    ApplicationProductCreation,
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductFamily,
    DataProductOwnershipTask,
    DataProductRelease,
    DataProductUseCase,
)
from app.data_products.review_model import DataProductReview
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_use_contracts.access_request_model import AccessRequestReview
from app.data_use_contracts.models import (
    DataUseContract,
    DataUseContractDataProduct,
    DataUseContractRevision,
)
from app.domains.feature_scope import ApplicationFeatureScope, DomainFeatureScope
from app.domains.model import Domain
from app.external_agents.model import (
    AgentInvocation,
    ExternalAgent,
    ExternalAgentToken,
    ExternalApplication,
    ExternalClient,
)
from app.external_applications.scan_model import ApplicationCatalogScanRequest
from app.glossaries.ai_mapping.model import MappingAnalysis, MappingSuggestion
from app.glossaries.collection_mapping.model import (
    CollectionMappingAnalysis,
    CollectionMappingSuggestion,
)
from app.glossaries.excel.model import ExcelImport, ExcelImportRow
from app.glossaries.model import Glossary
from app.investigations.model import (
    Investigation,
    InvestigationEvidence,
    InvestigationFindingSet,
)
from app.logical_data_models.ai_mapping.model import (
    PhysicalMappingAnalysis,
    PhysicalMappingSuggestion,
)
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalDataModelRelationship,
    LogicalDataType,
    LogicalEntity,
    LogicalEntityAssetMapping,
    LogicalRelationship,
    LogicalRelationshipAttributePair,
)
from app.mcp.mutation_model import UseCaseCreationRequest
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.semantic_index.administration.model import SemanticWorkerHeartbeat
from app.semantic_index.model import (
    SemanticIndexJob,
    SemanticIndexRecord,
    SemanticModelRegistry,
)
from app.source_systems.catalog_session_model import (
    CatalogEditorDraft,
    CatalogMutationReceipt,
)
from app.source_systems.filter_group_model import (
    FilterGroup,
    FilterGroupMember,
    FilterGroupPolicy,
)
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.model import (
    SourceScanSubmission,
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.source_systems.progress_model import ScanScopeDisplay
from app.source_systems.scan_history_model import (
    ScanDiagnostic,
    ScanOperation,
    ScanScopeHistory,
)
from app.source_systems.scan_model import (
    DiscoveredContainer,
    ScanDomainRule,
    ScanPolicy,
    ScanScopeRule,
)
from app.source_systems.telemetry_model import ScanTelemetryRecord
from app.tags.models import Tag, TagAssignment
from app.taxonomy.model import TaxonomySourceMapping
from app.unity_catalog.lineage.model import LineageSchedule
from app.unity_catalog.marketplace_catalog_model import MarketplaceCatalogAssignment
from app.unity_catalog.runtime_model import (
    RuntimeLineageCheckpoint,
    RuntimeLineageWindow,
)
from app.unity_catalog.sql_warehouse.model import (
    DatabricksAuditEvent,
    SqlExtractionCheckpoint,
    SqlExtractionPhase,
)
from app.unity_catalog.sync.staging_model import (
    StagedCatalogWork,
    StagedChange,
    StagedConflict,
    StagedDiscovery,
    StagedFinalizationReceipt,
    StagedObservation,
    StagedPage,
    StagedPopulation,
    UnityProviderQuota,
)
from app.use_cases.model import (
    StrategicDriver,
    UseCase,
    UseCaseActivity,
    UseCaseBusinessTerm,
    UseCaseStrategicDriver,
)
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from app.users.oidc_model import OidcFlow

__all__ = [
    "AssetHistory",
    # Explicit registration keeps scan recovery and provider coordination visible to schema tooling.
    "StagedCatalogWork",
    "StagedFinalizationReceipt",
    "UnityProviderQuota",
    "ScanTelemetryRecord",
    "ScanOperation",
    "ScanDiagnostic",
    "StagedConflict",
    "StagedChange",
    "StagedDiscovery",
    "StagedObservation",
    "StagedPage",
    "StagedPopulation",
    "ProductCompatibilityAssessment",
    "ApplicationCatalogScanRequest",
    "SourceLineageObservation",
    "FilterGroup",
    "FilterGroupMember",
    "FilterGroupPolicy",
    "ScanPolicy",
    "ScanScopeRule",
    "ScanDomainRule",
    "DiscoveredContainer",
    "BusinessRule",
    "BusinessRuleDataQualityCheck",
    "BusinessRuleLogicalAttribute",
    "BusinessRuleLogicalEntity",
    "BrandingAsset",
    "BrandingProfile",
    "BusinessAttributeLogicalAttributeMapping",
    "BusinessObjectLogicalEntityMapping",
    "DataProductFamily",
    "ApplicationProductCreation",
    "DataProductRelease",
    "DataProductReview",
    "ExcelImport",
    "ExcelImportRow",
    "ApplicationDomain",
    "UserApplicationDomainResponsibility",
    "AuditRecord",
    "AuditRecordSubject",
    "AccessRequestReview",
    "AgentConversation",
    "AgentGenerationCapacity",
    "AgentGenerationLease",
    "AgentMessage",
    "Asset",
    "AssetAttributeType",
    "AssetAttributeValue",
    "AssetRelationship",
    "AssetRelationshipType",
    "AssetRelationshipTypeConstraint",
    "AssetType",
    "BusinessTerm",
    "BusinessTermAssetMapping",
    "BusinessValue",
    "BusinessTermRelationship",
    "BusinessTermRevision",
    "BusinessTermRevisionProperty",
    "Classification",
    "ClassificationAssignment",
    "Comment",
    "CommentRevision",
    "CriticalDataElement",
    "DataQualityAssessment",
    "DataQualityCheck",
    "DataQualityExecution",
    "DataQualityResult",
    "DataIssue",
    "DataIssueAction",
    "DataIssueEvidence",
    "DataIssueEvent",
    "DataIssueRevision",
    "DataIssueExternalLink",
    "DataIssueQualityCondition",
    "DataIssueQualityOccurrence",
    "DataIssueSubject",
    "DataProduct",
    "DataProductFavorite",
    "DataProductAsset",
    "DataProductBusinessTerm",
    "DataProductOwnershipTask",
    "DataProductUseCase",
    "DataUseContract",
    "DataUseContractDataProduct",
    "DataUseContractRevision",
    "Domain",
    "ApplicationFeatureScope",
    "DomainFeatureScope",
    "ExternalAgentToken",
    "ExternalClient",
    "ExternalAgent",
    "ExternalApplication",
    "AgentInvocation",
    "Glossary",
    "MappingAnalysis",
    "MappingSuggestion",
    "CollectionMappingAnalysis",
    "CollectionMappingSuggestion",
    "PhysicalMappingAnalysis",
    "PhysicalMappingSuggestion",
    "Investigation",
    "InvestigationEvidence",
    "InvestigationFindingSet",
    "MarketplaceActivity",
    "LineageSourceScope",
    "LogicalAttribute",
    "LogicalAttributeAssetMapping",
    "LogicalDataModel",
    "LogicalDataModelRelationship",
    "LogicalDataType",
    "LogicalEntity",
    "LogicalEntityAssetMapping",
    "LogicalRelationship",
    "LogicalRelationshipAttributePair",
    "RelationshipType",
    "SemanticIndexJob",
    "SemanticIndexRecord",
    "SemanticModelRegistry",
    "SemanticWorkerHeartbeat",
    "CatalogEditorDraft",
    "CatalogMutationReceipt",
    "MarketplaceCatalogAssignment",
    "LineageSchedule",
    "RuntimeLineageCheckpoint",
    "RuntimeLineageWindow",
    "DatabricksAuditEvent",
    "SqlExtractionCheckpoint",
    "SqlExtractionPhase",
    "ScanScopeDisplay",
    "ScanScopeHistory",
    "SourceScanSubmission",
    "SourceSystem",
    "SourceSystemConnection",
    "SourceSystemSyncRun",
    "SourceSystemSyncSchedule",
    "Tag",
    "TagAssignment",
    "TaxonomySourceMapping",
    "StrategicDriver",
    "UseCaseStrategicDriver",
    "UseCase",
    "UseCaseActivity",
    "UseCaseCreationRequest",
    "UseCaseBusinessTerm",
    "UserDomainResponsibility",
    "User",
    "OidcFlow",
]

# Install eligibility and effective-assignment invariants once every model is registered.
from app.assets import domain_resolution as _domain_resolution  # noqa: F401, E402
from app.assets import source_metadata as _source_metadata  # noqa: F401, E402

# History validates writes after assignment and description stewardship have settled.
# isort: split
from app.assets import history_service as _history_service  # noqa: F401, E402
