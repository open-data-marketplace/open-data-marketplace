"""One registry of public projections; no alternate persisted metadata model."""

from dataclasses import dataclass

from sqlalchemy import Select, String, cast, exists, false, func, literal, or_, select

from app.application_domains.model import ApplicationDomain
from app.assets.model import Asset
from app.authorization.experience_access import guest_catalogue_available
from app.business_rules.model import BusinessRule
from app.business_terms.models.revision import BusinessTermRevision as Revision
from app.business_terms.models.term import BusinessTerm
from app.classifications.model import Classification
from app.core.database.base import Base
from app.critical_data_elements.model import CriticalDataElement as CDE
from app.data_issues.model import DataIssue
from app.data_issues.service import visible_issues
from app.data_products.model import DataProduct
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_use_contracts.models.contract import DataUseContract
from app.discovery.visibility import PublicVisibility
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalDataType,
    LogicalEntity,
    LogicalRelationship,
    LogicalRelationshipAttributePair,
)
from app.source_systems.model import SourceSystem
from app.tags.models import Tag
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User


@dataclass(frozen=True)
class Category:
    # Public fields are allowlisted independently of internal ORM/audit attributes.
    kind: str
    slug: str
    title: str
    description: str
    model: type[Base]
    fields: tuple[str, ...] = ()
    owner: str | None = None
    api_slug: str | None = None

    signed_in: bool = False

    def query(self, actor: User | None = None) -> Select:
        # Publish only fields from the approved revision and the shared discovery policy.
        model = self.model
        identity = model.__table__.c.id
        name = model.__table__.c.get(
            "name",
            literal(self.title.removesuffix("s") + " #") + cast(identity, String),
        )
        if self.kind == "data_issue":
            name = DataIssue.title
        description = model.__table__.c.get(
            "description", model.__table__.c.get("definition", literal(""))
        )
        if self.kind in {"business_term", "critical_data_element"}:
            name, description = (
                Revision.name,
                func.coalesce(BusinessTerm.reference_definition, Revision.definition),
            )
        elif self.kind == "data_product":
            description = DataProduct.definition
        if self.kind == "source_system":
            # Source navigation uses the public explorer identity, never operational prose.
            description = literal("")
        columns = [
            identity.label("id"),
            name.label("name"),
            description.label("description"),
            model.updated_at,
        ]
        columns += [model.__table__.c[field] for field in self.fields]
        if self.kind == "business_term":
            columns.append(Revision.kind.label("kind"))
        # Select only reviewed fields, never serializing a whole ORM record.
        statement = select(*columns).select_from(model)
        if actor is None or actor.role == "guest":
            # Alternate Markdown representations respect the same application switches as JSON.
            statement = statement.where(guest_catalogue_available(self.kind))
        if self.kind == "business_term":
            statement = statement.join(
                Revision, Revision.id == BusinessTerm.effective_published_revision_id
            )
        elif self.kind == "critical_data_element":
            statement = statement.join(
                BusinessTerm, BusinessTerm.id == CDE.business_term_id
            ).join(
                Revision, Revision.id == BusinessTerm.effective_published_revision_id
            )
        # Restricted categories use the same actor visibility as their JSON collections.
        if self.signed_in:
            if actor is None or actor.is_disabled:
                return statement.where(false())
            if self.kind == "data_issue":
                return statement.where(visible_issues(actor))
            return statement

        # Logical documents require published ancestry as well as a published record.
        if self.kind in {
            "logical_data_model",
            "logical_entity",
            "logical_attribute",
            "logical_data_type",
            "logical_relationship",
        }:
            statement = statement.where(model.__table__.c.status == "published")
            if self.kind == "logical_data_model":
                return statement
            published_models = select(LogicalDataModel.id).where(
                LogicalDataModel.status == "published"
            )
            published_entities = select(LogicalEntity.id).where(
                LogicalEntity.status == "published",
                LogicalEntity.logical_data_model_id.in_(published_models),
            )
            if self.kind == "logical_attribute":
                return statement.where(
                    LogicalAttribute.logical_entity_id.in_(published_entities)
                )
            statement = statement.where(
                model.__table__.c.logical_data_model_id.in_(published_models)
            )
            if self.kind == "logical_relationship":
                statement = statement.where(
                    LogicalRelationship.source_entity_id.in_(published_entities),
                    LogicalRelationship.target_entity_id.in_(published_entities),
                )
            return statement

        if self.kind == "logical_relationship_attribute_pair":
            relationship = BY_KIND["logical_relationship"].query().subquery()
            attribute = BY_KIND["logical_attribute"].query().subquery()
            return statement.where(
                LogicalRelationshipAttributePair.relationship_id.in_(
                    select(relationship.c.id)
                ),
                LogicalRelationshipAttributePair.source_attribute_id.in_(
                    select(attribute.c.id)
                ),
                LogicalRelationshipAttributePair.target_attribute_id.in_(
                    select(attribute.c.id)
                ),
            )

        # Keep quality evidence attached to Assets still eligible for discovery.
        assets = select(Asset.id).where(Asset.marketplace_retired_at.is_(None))
        if self.kind == "data_asset":
            statement = statement.where(Asset.marketplace_retired_at.is_(None))
        if self.kind in {"data_quality_check", "data_quality_assessment"}:
            return statement.where(model.__table__.c.asset_id.in_(assets))
        checks = select(DataQualityCheck.id).where(
            DataQualityCheck.asset_id.in_(assets)
        )
        if self.kind == "data_quality_result":
            return statement.where(DataQualityResult.check_id.in_(checks))
        if self.kind == "data_quality_execution":
            return statement.where(
                or_(
                    ~exists(
                        select(DataQualityResult.id).where(
                            DataQualityResult.execution_id == DataQualityExecution.id
                        )
                    ),
                    exists(
                        select(DataQualityResult.id).where(
                            DataQualityResult.execution_id == DataQualityExecution.id,
                            DataQualityResult.check_id.in_(checks),
                        )
                    ),
                )
            )
        if self.kind in {"application_domain", "source_system", "use_case_activity"}:
            return statement
        return statement.where(PublicVisibility().clause(self.kind))


CORE_CATEGORIES = (
    Category(
        "application_domain",
        "application-domains",
        "Application Domains",
        "Application context, hierarchy and associated Source systems.",
        ApplicationDomain,
    ),
    Category(
        "source_system",
        "source-systems",
        "Source systems",
        "Public source identities connecting Application Domains to Data Assets.",
        SourceSystem,
        ("source_type", "is_active"),
    ),
    Category(
        "domain",
        "domains",
        "Data Domains",
        "Business ownership and related catalogue metadata.",
        Domain,
        owner="functional_owner_id",
    ),
    Category(
        "data_product",
        "data-products",
        "Data Products",
        "Published products connecting meaning to technical assets.",
        DataProduct,
        ("status", "type", "update_frequency", "certification_status"),
        "data_product_owner_id",
    ),
    Category(
        "use_case",
        "use-cases",
        "Use Cases",
        "Business uses, their activities and expected benefits.",
        UseCase,
        ("status", "type", "business_objective"),
        "use_case_owner_id",
    ),
    Category(
        "glossary",
        "glossaries",
        "Glossaries",
        "Public Glossaries and Business layer Collections.",
        Glossary,
        ("status", "is_collection"),
        "glossary_owner_id",
    ),
    Category(
        "business_term",
        "business-terms",
        "Business Terms",
        "Published Business Terms, Business Objects and Business Attributes.",
        BusinessTerm,
        owner="business_term_owner_id",
    ),
    Category(
        "data_asset",
        "data-assets",
        "Data Assets",
        "Non-archived technical assets, containment and lineage.",
        Asset,
        ("status", "external_qualified_name"),
        "data_owner_id",
        "assets",
    ),
    Category(
        "critical_data_element",
        "critical-data-elements",
        "Critical Data Elements",
        "Approved critical designations of published business meaning.",
        CDE,
        ("status", "criticality", "justification", "business_impact", "review_date"),
        "owner_id",
    ),
    Category(
        "tag",
        "tags",
        "Tags",
        "Active shared labels and their public assignments.",
        Tag,
        ("color", "slug"),
    ),
    Category(
        "classification",
        "classifications",
        "Classifications",
        "Enterprise confidentiality levels and resolved assignments.",
        Classification,
        ("code", "rank"),
    ),
)
CATEGORIES = (
    *CORE_CATEGORIES,
    Category(
        "use_case_activity",
        "use-case-activities",
        "Use Case Activities",
        "Work performed within Use Cases.",
        UseCaseActivity,
        ("activity_type",),
    ),
    Category(
        "logical_data_model",
        "logical-data-models",
        "Logical Data Models",
        "Published logical structures and their metadata.",
        LogicalDataModel,
        ("status", "code", "version"),
    ),
    Category(
        "logical_entity",
        "logical-entities",
        "Logical Entities",
        "Published entities in Logical Data Models.",
        LogicalEntity,
        ("status", "code"),
    ),
    Category(
        "logical_attribute",
        "logical-attributes",
        "Logical Attributes",
        "Published attributes, data types and identifiers.",
        LogicalAttribute,
        (
            "status",
            "code",
            "data_type",
            "length",
            "precision",
            "scale",
            "is_primary_identifier",
            "is_foreign_identifier",
            "is_mandatory",
        ),
    ),
    Category(
        "logical_data_type",
        "logical-data-types",
        "Logical Data Types",
        "Published reusable types within Logical Data Models.",
        LogicalDataType,
        ("status", "code"),
    ),
    Category(
        "logical_relationship",
        "logical-relationships",
        "Logical Relationships",
        "Published relationships and cardinalities between Logical Entities.",
        LogicalRelationship,
        (
            "status",
            "inverse_name",
            "source_cardinality",
            "target_cardinality",
            "is_identifying",
        ),
    ),
    Category(
        "logical_relationship_attribute_pair",
        "logical-relationship-attribute-pairs",
        "Logical Attribute Pairs",
        "Explicit source and target Attribute pairs for Logical Relationships.",
        LogicalRelationshipAttributePair,
        ("ordinal",),
    ),
    Category(
        "data_quality_check",
        "data-quality-checks",
        "Data Quality Checks",
        "Quality conditions attached to discoverable Assets.",
        DataQualityCheck,
        ("status", "check_type", "severity", "weight", "freshness_interval_hours"),
    ),
    Category(
        "data_quality_result",
        "data-quality-results",
        "Data Quality Results",
        "Outcomes and scalar measurements for Data Quality Checks.",
        DataQualityResult,
        ("outcome", "record_status", "measured_value", "measured_unit", "executed_at"),
    ),
    Category(
        "data_quality_execution",
        "data-quality-executions",
        "Data Quality Executions",
        "Runs that produced Data Quality Results.",
        DataQualityExecution,
        ("execution_status", "execution_kind", "started_at", "completed_at"),
    ),
    Category(
        "data_quality_assessment",
        "data-quality-assessments",
        "Data Quality Assessments",
        "Current and historical Asset quality scores and coverage.",
        DataQualityAssessment,
        (
            "score",
            "coverage",
            "rag_status",
            "record_status",
            "assessed_at",
            "total_checks",
            "passed_checks",
            "warned_checks",
            "failed_checks",
            "error_checks",
            "missing_checks",
        ),
    ),
)
RESTRICTED_CATEGORIES = (
    Category(
        "business_rule",
        "business-rules",
        "Business Rules",
        "Governed requirements and their implementation.",
        BusinessRule,
        (
            "status",
            "code",
            "rule_type",
            "severity",
            "version",
            "expression",
            "expression_language",
        ),
        signed_in=True,
    ),
    Category(
        "data_issue",
        "data-issues",
        "Data Issues",
        "Data concerns the signed-in user may view.",
        DataIssue,
        (
            "reference",
            "status",
            "category",
            "severity",
            "priority",
            "target_at",
            "expected_state",
            "business_impact",
        ),
        signed_in=True,
    ),
    Category(
        "data_use_contract",
        "data-use-contracts",
        "Data Use Contracts",
        "Usage agreements between Use Case Activities and Data Products.",
        DataUseContract,
        (
            "status",
            "purpose",
            "justification",
            "start_date",
            "end_date",
            "deployment_state",
        ),
        signed_in=True,
    ),
)
BY_SLUG = {
    category.slug: category for category in (*CATEGORIES, *RESTRICTED_CATEGORIES)
}
BY_KIND = {
    category.kind: category for category in (*CATEGORIES, *RESTRICTED_CATEGORIES)
}
# Classifications have no existing JSON detail endpoint to negotiate.
BY_API = {
    category.api_slug or category.slug: category
    for category in (*CATEGORIES, *RESTRICTED_CATEGORIES)
    if category.kind == "logical_data_model"
    or (category in CORE_CATEGORIES and category.kind != "classification")
    or category.signed_in
}
