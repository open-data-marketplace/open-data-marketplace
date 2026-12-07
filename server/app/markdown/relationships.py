"""Bounded graph navigation over the existing Marketplace associations."""

from dataclasses import dataclass

from sqlalchemy import ColumnElement, Select, literal, select
from sqlalchemy.orm import InstrumentedAttribute

from app.assets.model import AssetRelationship, AssetRelationshipType
from app.business_rules.model import (
    BusinessRuleDataQualityCheck,
    BusinessRuleLogicalAttribute,
    BusinessRuleLogicalEntity,
)
from app.classifications.discovery import effective_relation
from app.classifications.model import ClassificationAssignment
from app.critical_data_elements.model import CriticalDataElement as CDE
from app.critical_data_elements.repository import related_asset_pairs
from app.data_issues.model import DataIssueSubject
from app.data_products.model import (
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.data_quality.model import DataQualityAssessment, DataQualityCheck
from app.data_use_contracts.models.data_product import DataUseContractDataProduct
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttributeAssetMapping,
    LogicalDataModelRelationship,
    LogicalEntityAssetMapping,
)
from app.relationships.models.relationship import (
    BusinessTermRelationship as TermRelationship,
)
from app.relationships.models.relationship_type import RelationshipType
from app.tags.entity_types import TagEntityType
from app.tags.models import TagAssignment
from app.use_cases.model import UseCaseBusinessTerm
from app.users.model import User

from .registry import BY_KIND, Category


@dataclass(frozen=True)
class Association:
    # Pair statements expose stable endpoints and a human-readable relationship type only.
    key: str
    source: str
    target: str
    pairs: Select


def foreign(key: str, source: str, target: str, column: str) -> Association:
    # Ordinary domain/glossary ownership is navigation, distinct from a human owner.
    model = BY_KIND[source].model.__table__
    return Association(
        key,
        source,
        target,
        select(
            model.c.id.label("source"),
            model.c[column].label("target"),
            literal(key).label("label"),
        ),
    )


def association_pairs(
    key: str,
    source: str,
    target: str,
    source_column: InstrumentedAttribute,
    target_column: InstrumentedAttribute,
    *criteria: ColumnElement[bool],
) -> Association:
    # Preserve the direction of catalogue assertions and filter unpublished mappings.
    return Association(
        key,
        source,
        target,
        select(
            source_column.label("source"),
            target_column.label("target"),
            literal(key.replace("-", " ")).label("label"),
        ).where(*criteria),
    )


def associations() -> tuple[Association, ...]:
    # Reuse the CDE's published physical mapping instead of inventing a Term-Asset model.
    mapped = related_asset_pairs().subquery()
    return (
        foreign("activity", "use_case_activity", "use_case", "use_case_id"),
        foreign("domain", "logical_data_model", "domain", "data_domain_id"),
        foreign(
            "application-domain",
            "logical_data_model",
            "application_domain",
            "application_domain_id",
        ),
        foreign(
            "model", "logical_entity", "logical_data_model", "logical_data_model_id"
        ),
        foreign(
            "model", "logical_data_type", "logical_data_model", "logical_data_model_id"
        ),
        foreign(
            "model",
            "logical_relationship",
            "logical_data_model",
            "logical_data_model_id",
        ),
        foreign("entity", "logical_attribute", "logical_entity", "logical_entity_id"),
        foreign(
            "type", "logical_attribute", "logical_data_type", "logical_data_type_id"
        ),
        foreign("source", "logical_relationship", "logical_entity", "source_entity_id"),
        foreign("target", "logical_relationship", "logical_entity", "target_entity_id"),
        foreign("asset", "data_quality_check", "data_asset", "asset_id"),
        Association(
            "output-quality-checks",
            "data_product",
            "data_quality_check",
            select(
                DataProductAsset.data_product_id.label("source"),
                DataQualityCheck.id.label("target"),
                literal("Output quality check").label("label"),
            ).join(
                DataQualityCheck, DataQualityCheck.asset_id == DataProductAsset.asset_id
            ),
        ),
        Association(
            "output-quality-assessments",
            "data_product",
            "data_quality_assessment",
            select(
                DataProductAsset.data_product_id.label("source"),
                DataQualityAssessment.id.label("target"),
                literal("Output quality assessment").label("label"),
            ).join(
                DataQualityAssessment,
                DataQualityAssessment.asset_id == DataProductAsset.asset_id,
            ),
        ),
        foreign("asset", "data_quality_assessment", "data_asset", "asset_id"),
        foreign("check", "data_quality_result", "data_quality_check", "check_id"),
        foreign(
            "execution", "data_quality_result", "data_quality_execution", "execution_id"
        ),
        foreign("domain", "business_rule", "domain", "data_domain_id"),
        foreign("domain", "data_issue", "domain", "data_domain_id"),
        foreign(
            "activity", "data_use_contract", "use_case_activity", "use_case_activity_id"
        ),
        foreign(
            "previous-version", "business_rule", "business_rule", "previous_version_id"
        ),
        Association(
            "model-relationship",
            "logical_data_model",
            "logical_data_model",
            select(
                LogicalDataModelRelationship.source_model_id.label("source"),
                LogicalDataModelRelationship.target_model_id.label("target"),
                LogicalDataModelRelationship.relationship_type.label("label"),
            ).where(LogicalDataModelRelationship.status == "active"),
        ),
        association_pairs(
            "implements",
            "business_term",
            "logical_entity",
            BusinessObjectLogicalEntityMapping.business_term_id,
            BusinessObjectLogicalEntityMapping.logical_entity_id,
            BusinessObjectLogicalEntityMapping.status == "active",
        ),
        association_pairs(
            "implements",
            "business_term",
            "logical_attribute",
            BusinessAttributeLogicalAttributeMapping.business_term_id,
            BusinessAttributeLogicalAttributeMapping.logical_attribute_id,
            BusinessAttributeLogicalAttributeMapping.status == "active",
        ),
        association_pairs(
            "physical-implementation",
            "logical_entity",
            "data_asset",
            LogicalEntityAssetMapping.logical_entity_id,
            LogicalEntityAssetMapping.asset_id,
            LogicalEntityAssetMapping.status == "active",
        ),
        association_pairs(
            "physical-implementation",
            "logical_attribute",
            "data_asset",
            LogicalAttributeAssetMapping.logical_attribute_id,
            LogicalAttributeAssetMapping.asset_id,
            LogicalAttributeAssetMapping.status == "active",
        ),
        association_pairs(
            "applies-to",
            "business_rule",
            "logical_entity",
            BusinessRuleLogicalEntity.business_rule_id,
            BusinessRuleLogicalEntity.logical_entity_id,
        ),
        association_pairs(
            "applies-to",
            "business_rule",
            "logical_attribute",
            BusinessRuleLogicalAttribute.business_rule_id,
            BusinessRuleLogicalAttribute.logical_attribute_id,
        ),
        association_pairs(
            "implemented-by",
            "business_rule",
            "data_quality_check",
            BusinessRuleDataQualityCheck.business_rule_id,
            BusinessRuleDataQualityCheck.data_quality_check_id,
        ),
        association_pairs(
            "governs",
            "data_use_contract",
            "data_product",
            DataUseContractDataProduct.data_use_contract_id,
            DataUseContractDataProduct.data_product_id,
        ),
        *(
            association_pairs(
                "subject", "data_issue", kind, DataIssueSubject.issue_id, column
            )
            for kind, column in (
                ("business_term", DataIssueSubject.business_term_id),
                ("glossary", DataIssueSubject.glossary_id),
                ("data_asset", DataIssueSubject.asset_id),
                ("data_product", DataIssueSubject.data_product_id),
                ("domain", DataIssueSubject.data_domain_id),
                ("application_domain", DataIssueSubject.application_domain_id),
                ("source_system", DataIssueSubject.source_system_id),
                ("use_case", DataIssueSubject.use_case_id),
                ("data_use_contract", DataIssueSubject.data_use_contract_id),
            )
        ),
        foreign(
            "attribute-pair",
            "logical_relationship_attribute_pair",
            "logical_relationship",
            "relationship_id",
        ),
        foreign(
            "source-attribute",
            "logical_relationship_attribute_pair",
            "logical_attribute",
            "source_attribute_id",
        ),
        foreign(
            "target-attribute",
            "logical_relationship_attribute_pair",
            "logical_attribute",
            "target_attribute_id",
        ),
        foreign(
            "source-concept",
            "business_term",
            "business_term",
            "referenced_business_concept_id",
        ),
        foreign(
            "parent",
            "application_domain",
            "application_domain",
            "parent_application_domain_id",
        ),
        foreign(
            "application-domain",
            "source_system",
            "application_domain",
            "application_domain_id",
        ),
        foreign("source-system", "data_asset", "source_system", "source_system_id"),
        foreign("domain", "data_product", "domain", "domain_id"),
        foreign("domain", "use_case", "domain", "domain_id"),
        foreign("domain", "glossary", "domain", "domain_id"),
        foreign("domain", "critical_data_element", "domain", "data_domain_id"),
        foreign("parent", "domain", "domain", "parent_domain_id"),
        foreign("parent", "glossary", "glossary", "glossary_parent_id"),
        foreign("glossary", "business_term", "glossary", "glossary_id"),
        foreign(
            "business-term",
            "critical_data_element",
            "business_term",
            "business_term_id",
        ),
        Association(
            "assets",
            "data_product",
            "data_asset",
            select(
                DataProductAsset.data_product_id.label("source"),
                DataProductAsset.asset_id.label("target"),
                literal("Linked asset").label("label"),
            ),
        ),
        Association(
            "terms",
            "data_product",
            "business_term",
            select(
                DataProductBusinessTerm.data_product_id.label("source"),
                DataProductBusinessTerm.business_term_id.label("target"),
                literal("Published term").label("label"),
            ).where(DataProductBusinessTerm.state == "published"),
        ),
        Association(
            "uses",
            "data_product",
            "use_case",
            select(
                DataProductUseCase.data_product_id.label("source"),
                DataProductUseCase.use_case_id.label("target"),
                literal("Used by").label("label"),
            ),
        ),
        Association(
            "terms",
            "use_case",
            "business_term",
            select(
                UseCaseBusinessTerm.use_case_id.label("source"),
                UseCaseBusinessTerm.business_term_id.label("target"),
                literal("Uses meaning").label("label"),
            ),
        ),
        Association(
            "physical-mapping",
            "business_term",
            "data_asset",
            select(
                mapped.c.term_id.label("source"),
                mapped.c.asset_id.label("target"),
                literal("Published product mapping").label("label"),
            ),
        ),
        Association(
            "physical-mapping",
            "critical_data_element",
            "data_asset",
            select(
                CDE.id.label("source"),
                mapped.c.asset_id.label("target"),
                literal("Associated business term mapping").label("label"),
            ).join(mapped, mapped.c.term_id == CDE.business_term_id),
        ),
        Association(
            "term-relationships",
            "business_term",
            "business_term",
            select(
                TermRelationship.subject_term_id.label("source"),
                TermRelationship.object_term_id.label("target"),
                RelationshipType.label.label("label"),
            )
            .join(
                RelationshipType,
                RelationshipType.id == TermRelationship.relationship_type_id,
            )
            .where(
                TermRelationship.state == "published",
                RelationshipType.state == "active",
            ),
        ),
        Association(
            "asset-relationships",
            "data_asset",
            "data_asset",
            select(
                AssetRelationship.source_asset_id.label("source"),
                AssetRelationship.target_asset_id.label("target"),
                AssetRelationshipType.name.label("label"),
            ).join(
                AssetRelationshipType,
                AssetRelationshipType.id == AssetRelationship.relationship_type_id,
            ),
        ),
        *(
            Association(
                "tags",
                kind.value,
                "tag",
                select(
                    TagAssignment.entity_id.label("source"),
                    TagAssignment.tag_id.label("target"),
                    literal("Tagged with").label("label"),
                ).where(TagAssignment.entity_type == kind.value),
            )
            for kind in TagEntityType
        ),
    )


@dataclass(frozen=True)
class RelationshipListing:
    key: str
    title: str
    category: Category
    query: Select


def listings(
    category: Category, identity: int, actor: User | None = None
) -> list[RelationshipListing]:
    # Filter destinations through exactly the same public projection as detail/index routes.
    results = []
    for association in associations():
        for reverse in (False, True):
            source = association.target if reverse else association.source
            target = association.source if reverse else association.target
            if source != category.kind:
                continue
            destination = BY_KIND[target]
            if destination.signed_in and actor is None:
                continue
            pairs = association.pairs.subquery()
            origin = pairs.c.target if reverse else pairs.c.source
            endpoint = pairs.c.source if reverse else pairs.c.target
            visible = destination.query(actor).subquery()
            query = (
                select(
                    visible.c.id, visible.c.name, visible.c.description, pairs.c.label
                )
                .join(pairs, endpoint == visible.c.id)
                .where(origin == identity)
                .distinct()
            )
            direction = "incoming" if reverse else "outgoing"
            key = f"{association.key}-{target}-{direction}"
            results.append(
                RelationshipListing(
                    key, f"{destination.title} ({direction})", destination, query
                )
            )
    if category.kind == "classification":
        # SQL discovery and per-document resolution use the application's shared inheritance engine.
        effective = effective_relation()
        for kind in ("data_asset", "data_product", "critical_data_element", "tag"):
            destination = BY_KIND[kind]
            visible = destination.query(actor).subquery()
            level = BY_KIND["classification"].model.__table__
            for direct in (False, True):
                if direct:
                    assignments = ClassificationAssignment.__table__
                    query = (
                        select(
                            visible.c.id,
                            visible.c.name,
                            visible.c.description,
                            literal("Direct").label("label"),
                        )
                        .join(assignments, assignments.c.target_id == visible.c.id)
                        .where(
                            assignments.c.target_type == kind.upper(),
                            assignments.c.classification_id == identity,
                        )
                    )
                else:
                    query = (
                        select(
                            visible.c.id,
                            visible.c.name,
                            visible.c.description,
                            literal("Effective (direct or inherited)").label("label"),
                        )
                        .join(effective, effective.c.target_id == visible.c.id)
                        .where(
                            effective.c.target_type == kind.upper(),
                            effective.c.rank
                            == select(level.c.rank)
                            .where(level.c.id == identity)
                            .scalar_subquery(),
                        )
                    )
                mode = "direct" if direct else "effective"
                results.append(
                    RelationshipListing(
                        f"{mode}-{kind}",
                        f"{destination.title} — {mode} classifications",
                        destination,
                        query,
                    )
                )
    return results
