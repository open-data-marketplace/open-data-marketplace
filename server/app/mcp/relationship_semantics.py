"""Verified relationship meaning; this module describes joins but cannot execute them."""

from collections.abc import Mapping
from typing import Literal

from fastmcp.tools import Tool
from pydantic import BaseModel
from sqlalchemy import ForeignKeyConstraint, UniqueConstraint


class RelationshipSemantics(BaseModel):
    source_entity: str
    target_entity: str
    join_path: list[str]
    cardinality: str
    optional: bool
    structural: bool = True
    governed_business_relationship: bool
    business_meaning: str
    authorization: str
    mcp_navigation: list[str]
    navigation_form: Literal["typed_edge", "bounded_embedded_context", "none"]
    integrity_constraints: list[str]
    analytical_inference: str


def relationships(registry: Mapping[str, Tool]) -> list[RelationshipSemantics]:
    """Validate actual FK/uniqueness metadata before describing narrowly supported navigation."""
    from app.application_domains.model import ApplicationDomain
    from app.assets.model import Asset, AssetRelationship
    from app.business_terms.asset_mapping import BusinessTermAssetMapping
    from app.business_terms.models.term import BusinessTerm
    from app.critical_data_elements.model import CriticalDataElement
    from app.data_issues.model import DataIssue, DataIssueSubject
    from app.data_products.model import (
        DataProduct,
        DataProductAsset,
        DataProductBusinessTerm,
        DataProductUseCase,
    )
    from app.data_quality.model import (
        DataQualityCheck,
        DataQualityExecution,
        DataQualityResult,
    )
    from app.source_systems.model import SourceSystem
    from app.use_cases.model import UseCase

    entities = {
        "data_product": DataProduct,
        "use_case": UseCase,
        "business_term": BusinessTerm,
        "data_asset": Asset,
        "source_system": SourceSystem,
        "application_domain": ApplicationDomain,
        "critical_data_element": CriticalDataElement,
        "data_quality_check": DataQualityCheck,
        "data_quality_execution": DataQualityExecution,
        "data_issue": DataIssue,
    }
    # Only domain meaning and checked navigation need annotations; table paths/cardinality are derived.
    specs = [
        (
            DataProductAsset,
            "data_product_id",
            "asset_id",
            "data_product",
            "data_asset",
            True,
            "Explicit Product membership; the Asset's unique membership does not grant access.",
            ["data_product_get", "data_asset_get"],
            "Membership supports navigation, not measured quality or quantified impact.",
        ),
        (
            DataProductUseCase,
            "data_product_id",
            "use_case_id",
            "data_product",
            "use_case",
            True,
            "Explicit registered consumer association; lifecycle/reuse definitions remain in the metric catalogue.",
            ["data_product_get", "use_case_get", "use_case_list_quality_risks"],
            "Potential exposure only; no verified business consequence or runtime consumption.",
        ),
        (
            DataProductBusinessTerm,
            "data_product_id",
            "business_term_id",
            "data_product",
            "business_term",
            True,
            "Governed Product/Term link with revision and publication state.",
            ["data_product_get", "business_term_get"],
            "A Product link is not an explicit Term/Asset mapping.",
        ),
        (
            BusinessTermAssetMapping,
            "business_term_id",
            "asset_id",
            "business_term",
            "data_asset",
            True,
            "Explicit Term/Asset mapping; eligibility and configured coverage use checked mapping services.",
            ["business_term_get", "data_quality_list_checks"],
            "Configured coverage requires the canonical lifecycle/direct-check population; it proves no execution or passing quality.",
        ),
        (
            CriticalDataElement,
            None,
            "business_term_id",
            "critical_data_element",
            "business_term",
            True,
            "A scoped designation points to a stable Term; designation lifecycle differs from Term publication.",
            ["cde_search", "business_term_get"],
            "Approved-CDE measurement population is defined by the versioned catalogue.",
        ),
        (
            DataQualityCheck,
            None,
            "asset_id",
            "data_quality_check",
            "data_asset",
            True,
            "One check directly targets an Asset, independent of containment hierarchy.",
            ["data_quality_get_check_history", "data_asset_get"],
            "Parent checks do not automatically cover child Assets.",
        ),
        (
            DataQualityResult,
            "check_id",
            "execution_id",
            "data_quality_check",
            "data_quality_execution",
            False,
            "A preserved check outcome belongs to an execution that may contain other Assets' results.",
            ["data_quality_list_checks", "data_quality_get_check_history"],
            "Execution identity never authorizes sibling Results; stale failure is not current failure.",
        ),
        (
            DataIssueSubject,
            "issue_id",
            "asset_id",
            "data_issue",
            "data_asset",
            True,
            "An issue subject has one typed target; other nullable target FKs represent alternative entity kinds.",
            ["data_issue_get", "data_asset_get"],
            "Issue impact is recorded context, not a calculated business consequence.",
        ),
        (
            DataIssueSubject,
            "issue_id",
            "data_product_id",
            "data_issue",
            "data_product",
            True,
            "An explicit issue subject can identify a Product.",
            ["data_issue_get", "data_product_get"],
            "The subject reference grants no Product access.",
        ),
        (
            Asset,
            None,
            "source_system_id",
            "data_asset",
            "source_system",
            False,
            "An Asset may name a Source System; source identity does not establish ownership.",
            ["data_asset_get", "source_system_get"],
            "No automatic business impact or Source-System quality score follows.",
        ),
        (
            SourceSystem,
            None,
            "application_domain_id",
            "source_system",
            "application_domain",
            False,
            "An optional Application Domain supplies hierarchy/custody context.",
            ["source_system_get"],
            "No complete Application Domain detail navigation is currently exposed.",
        ),
        (
            ApplicationDomain,
            None,
            "parent_application_domain_id",
            "application_domain",
            "application_domain",
            False,
            "Optional structural ancestry; visibility and effective custody stay in checked policies.",
            [],
            "Ancestry is not itself an authorization grant.",
        ),
        (
            AssetRelationship,
            "source_asset_id",
            "target_asset_id",
            "data_asset",
            "data_asset",
            False,
            "Typed Asset edges include containment and lineage; the relationship type must be honored.",
            ["data_asset_get_lineage", "data_management_list_related_entities"],
            "Structural containment does not inherit checks or prove quantified impact.",
        ),
    ]
    from app.mcp.catalog import build_catalog

    registered = set(registry)
    capabilities = {entry.name: entry for entry in build_catalog(registry)}
    result = []
    for (
        model,
        source_fk,
        target_fk,
        source,
        target,
        governed,
        meaning,
        tools,
        inference,
    ) in specs:
        table = model.__table__
        names = [source_fk, target_fk] if source_fk else [target_fk]
        path = []
        for name in names:
            column = table.c[name]
            expected = entities[
                source if source_fk and name == source_fk else target
            ].__table__
            foreign_keys = [
                key
                for key in column.foreign_keys
                if key.column.table is expected and key.column.primary_key
            ]
            if len(foreign_keys) != 1:
                raise ValueError(f"Unverified relationship: {table.name}.{name}")
            key = foreign_keys[0]
            assert isinstance(key.constraint, ForeignKeyConstraint)
            path.append(f"{table.name}.{name} -> {key.target_fullname}")
        unique = {
            tuple(c.name for c in constraint.columns)
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint)
        }
        cardinality = (
            "many-to-one"
            if source_fk is None
            else "one-to-many"
            if (target_fk,) in unique
            else "many-to-many"
        )
        available = [name for name in tools if name in registered]
        form = (
            "typed_edge"
            if available
            and any(
                edge.entity_type == target and edge.consumer in available
                for edge in capabilities[available[0]].downstream
            )
            else "none"
        )
        if (
            target == "data_quality_execution"
            and "data_quality_get_check_history" in capabilities
            and any(
                identifier.path == "executions[].id"
                and identifier.entity_type == target
                for identifier in capabilities[
                    "data_quality_get_check_history"
                ].returned_identifiers
            )
        ):
            form = "bounded_embedded_context"
        result.append(
            RelationshipSemantics(
                source_entity=source,
                target_entity=target,
                join_path=path,
                cardinality=cardinality,
                optional=bool(source_fk is not None or table.c[target_fk].nullable),
                governed_business_relationship=governed,
                business_meaning=meaning,
                authorization="Independently authorize each target and aggregation population using existing checked services; private subjects and Agent scope remain enforced.",
                mcp_navigation=available if form != "none" else [],
                navigation_form=form,
                analytical_inference=inference,
                integrity_constraints=sorted(
                    constraint.name
                    for constraint in [*table.constraints, *table.indexes]
                    if constraint.name
                ),
            )
        )
    return result
