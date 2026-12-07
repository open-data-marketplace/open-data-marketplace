"""Explore explicit Business layer mappings through exact Data Product entries."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import partial
from typing import Literal, cast

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select, true
from sqlalchemy.orm import Session, aliased, joinedload

from app.assets.lineage_schemas import LineageAssetContext
from app.assets.lineage_service import _resolve_hierarchy_contexts
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.assets.schemas import AssetTypeSummary
from app.business_terms.linkage_schemas import (
    BusinessLinkageCollection,
    BusinessLinkageEdge,
    BusinessLinkageKind,
    BusinessLinkageLimit,
    BusinessLinkageLimits,
    BusinessLinkageMapping,
    BusinessLinkageNode,
    BusinessLinkageResponse,
    BusinessLinkageSummary,
)
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import (
    BusinessConceptOrigin,
    BusinessOriginOwner,
    SourceCollection,
)
from app.business_terms.service import readable_term
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductRelease,
    DataProductUseCase,
)
from app.data_products.publication_service import readable_product
from app.data_products.release_compatibility import snapshot_asset_ids
from app.discovery.catalogue import PublicCatalogue
from app.discovery.visibility import PublicVisibility
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_visibility_clause, visibility_clause
from app.logical_data_models.attribute_metadata import display_type
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalDataType,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.logical_data_models.schemas import (
    LogicalDataModelBrowseReference,
    LogicalEntityBrowseReference,
)
from app.source_systems.schemas import SourceSystemSummary
from app.use_cases.model import UseCase
from app.use_cases.service import read_use_case
from app.users.model import User

MAX_NODES = 200
MAX_EDGES = 400
MAX_ROWS = 1000
Relationship = Literal[
    "imported_into",
    "represented_by",
    "implemented_by",
    "column_of",
    "included_in",
    "consumed_by",
]
LineageView = Literal["local", "cross_domain"]
Lane = Literal["business", "logical", "physical", "product", "use_case"]


def _asset_data_types(db: Session, ids: set[int]) -> dict[int, str]:
    # Disclose only physical type labels, not arbitrary connector metadata.
    result: dict[int, str] = {}
    for identity, native, generic in db.execute(
        select(
            Asset.id,
            Asset.metadata_json["native_type"].as_string(),
            Asset.metadata_json["data_type"].as_string(),
        ).where(Asset.id.in_(ids))
    ):
        value = native or generic
        if isinstance(value, str) and value.strip():
            result[identity] = value
    for identity, value in db.execute(
        select(
            AssetAttributeValue.asset_id,
            func.coalesce(
                AssetAttributeValue.value_text, AssetAttributeValue.value_string
            ),
        )
        .join(
            AssetAttributeType,
            AssetAttributeType.id == AssetAttributeValue.attribute_type_id,
        )
        .where(
            AssetAttributeValue.asset_id.in_(ids),
            AssetAttributeType.code.in_(("native_type", "data_type")),
            AssetAttributeType.is_active.is_(True),
            AssetAttributeType.is_multi_value.is_(False),
        )
        .order_by(AssetAttributeType.code, AssetAttributeType.id)
    ):
        if value:
            result[identity] = value
    return result


class ExplorerNode(BaseModel):
    """Safe, bounded inspector context travels with the graph to avoid selection races."""

    id: str
    object_id: int
    kind: str
    lane: Lane
    name: str
    definition: str | None = None
    business_objective: str | None = None
    context: str | None = None
    status: str | None = None
    qualified_name: str | None = None
    parent: str | None = None
    source_system: str | None = None
    data_type: str | None = None
    version: str | None = None
    domain: str | None = None
    owner: str | None = None
    route: str | None = None
    collection: SourceCollection | None = None
    data_domain: SourceCollection | None = None
    is_imported: bool = False
    referenced_business_concept_id: int | None = None
    origin: BusinessConceptOrigin | None = None
    adopted_collections: list[SourceCollection] = Field(default_factory=list)
    archived: bool = False
    branch_ids: list[str] = Field(default_factory=list)


class ExplorerEdge(BaseModel):
    id: str
    source: str
    target: str
    relationship: Relationship
    evidence: str


class ExplorerGraph(BaseModel):
    root_id: str
    root_kind: Literal[
        "business_object",
        "business_attribute",
        "logical_entity",
        "logical_attribute",
        "data_product",
        "use_case",
        "asset",
    ]
    root_object_id: int
    nodes: list[ExplorerNode]
    edges: list[ExplorerEdge]
    counts: dict[str, int]
    counts_by_kind: dict[str, int]
    complete: bool = True
    scope: str = "Visible catalogue; published logical models and active mappings"
    node_limit: int = MAX_NODES
    edge_limit: int = MAX_EDGES
    warnings: list[str] = Field(default_factory=list)
    lineage_view: LineageView | None = None
    selected_business_id: str | None = None


@dataclass
class _LinkageProjection:
    """Project the existing checked traversal without expanding Products or consumers."""

    nodes: dict[str, BusinessLinkageNode] = field(default_factory=dict)
    edges: dict[str, BusinessLinkageEdge] = field(default_factory=dict)

    def add_node(
        self,
        node: ExplorerNode,
        *,
        code: str | None = None,
        collection: BusinessLinkageCollection | None = None,
        model: LogicalDataModel | None = None,
        entity: LogicalEntity | None = None,
        asset: Asset | None = None,
        parents: list[Asset] | None = None,
    ) -> None:
        # Only the three semantic levels enter this contract; definitions are previews, not inspector payloads.
        if node.lane not in ("business", "logical", "physical"):
            raise ValueError("Unexpected semantic linkage lane")
        if node.kind not in (
            "business_object",
            "business_attribute",
            "logical_entity",
            "logical_attribute",
            "table",
            "view",
            "column",
            "collection",
            "field",
        ):
            raise ValueError("Unexpected semantic linkage kind")
        definition = node.definition
        if definition and len(definition) > 500:
            definition = definition[:497] + "..."
        self.nodes[node.id] = BusinessLinkageNode(
            id=node.id,
            object_id=node.object_id,
            kind=node.kind,
            lane=node.lane,
            name=node.name,
            code=code,
            definition=definition,
            is_root=node.lane == "business",
            status=node.status,
            collection=collection,
            logical_model=LogicalDataModelBrowseReference.model_validate(model)
            if model
            else None,
            parent_entity=LogicalEntityBrowseReference.model_validate(entity)
            if entity
            else None,
            data_type=node.data_type,
            qualified_name=node.qualified_name,
            asset_type=AssetTypeSummary.model_validate(asset.asset_type)
            if asset
            else None,
            source_system=SourceSystemSummary.model_validate(asset.source_system)
            if asset and asset.source_system
            else None,
            parent_assets=[
                LineageAssetContext(
                    id=parent.id, name=parent.name, display_name=parent.display_name
                )
                for parent in parents or []
            ],
        )

    def add_mapping(
        self,
        source: str,
        target: str,
        relationship: Literal["represented_by", "implemented_by"],
        table: str,
        identity: int,
        mapping_type: str,
    ) -> None:
        # Persisted assertion IDs keep independent mappings distinct even when nodes converge.
        mapping = BusinessLinkageMapping.model_validate(
            {"table": table, "id": identity, "mapping_type": mapping_type}
        )
        key = f"{relationship}:{table}:{identity}"
        self.edges[key] = BusinessLinkageEdge(
            id=key,
            source=source,
            target=target,
            relationship=relationship,
            label="Represented by"
            if relationship == "represented_by"
            else "Implemented by",
            mapping=mapping,
        )

    def response(self, root_id: str) -> BusinessLinkageResponse:
        # Order by stable identities and count the authorized graph after deduplication.
        nodes = sorted(
            self.nodes.values(), key=lambda node: (node.lane, node.object_id, node.kind)
        )
        edges = sorted(
            self.edges.values(),
            key=lambda edge: (edge.relationship, edge.mapping.table, edge.mapping.id),
        )
        if len(nodes) > MAX_NODES or len(edges) > MAX_EDGES:
            raise HTTPException(422, "Data Explorer exceeds the display limit.")
        kind_counts: dict[BusinessLinkageKind, int] = {}
        for node in nodes:
            kind_counts[node.kind] = kind_counts.get(node.kind, 0) + 1
        return BusinessLinkageResponse(
            root=self.nodes[root_id],
            nodes=nodes,
            edges=edges,
            limits=BusinessLinkageLimits(
                nodes=MAX_NODES,
                edges=MAX_EDGES,
                mapping_rows=MAX_ROWS,
                context_rows_per_hop=MAX_ROWS,
            ),
            summary=BusinessLinkageSummary(
                business_concepts=sum(n.lane == "business" for n in nodes),
                logical_concepts=sum(n.lane == "logical" for n in nodes),
                physical_implementations=sum(n.lane == "physical" for n in nodes),
                nodes=len(nodes),
                edges=len(edges),
                by_kind=kind_counts,
            ),
        )


def read_business_linkage(
    db: Session, user: User, term_id: int
) -> BusinessLinkageResponse:
    # Reuse one authorized traversal and request transaction, stopping before Product membership queries.
    projection = _LinkageProjection()
    try:
        result = _read_business_graph(db, user, term_id, _linkage=projection)
        assert isinstance(result, BusinessLinkageResponse)
        return result
    except HTTPException as error:
        # Unknown and unreadable roots share one response rather than revealing private Collection membership.
        if error.status_code == 404:
            raise HTTPException(404, "Business concept not found") from None
        # Bound failures disclose configured limits, never partial graphs or restricted object totals.
        if error.status_code == 422 and (
            isinstance(error.detail, str)
            and error.detail.startswith("Data Explorer exceeds")
            or isinstance(error.detail, dict)
            and error.detail.get("code") == "graph_context_limit_exceeded"
        ):
            raise HTTPException(
                422,
                BusinessLinkageLimit(
                    limits=BusinessLinkageLimits(
                        nodes=MAX_NODES,
                        edges=MAX_EDGES,
                        mapping_rows=MAX_ROWS,
                        context_rows_per_hop=MAX_ROWS,
                    )
                ).model_dump(),
            ) from None
        raise


def _bounded[RowType](rows: Iterable[RowType]) -> list[RowType]:
    # Refuse an incomplete exploration instead of silently dropping valid paths.
    result = list(rows)
    if len(result) > MAX_ROWS:
        raise HTTPException(
            422,
            "Data Explorer exceeds the display limit. Narrow the recorded mappings.",
        )
    return result


def parent_membership_allowed(
    release: DataProductRelease | None, column_id: int, table_id: int
) -> bool:
    # A declared column projection is authoritative; omission from it is not column exposure.
    if release is None:
        return True
    elements = release.schema_snapshot.get("elements")
    if not isinstance(elements, dict):
        return False
    for name, value in elements.items():
        if not isinstance(value, dict) or value.get("kind") not in {"column", "field"}:
            continue
        parent = value.get("parent")
        # Managed snapshots qualify element names by output port; parent names remain local to that port.
        if isinstance(parent, str):
            parent_key = f"{name.rsplit('/', 1)[0]}/{parent}" if "/" in name else parent
            parent_element = elements.get(parent_key)
        else:
            parent_element = parent
        if (
            isinstance(parent_element, dict)
            and parent_element.get("asset_id") == table_id
        ):
            return column_id in snapshot_asset_ids(release.schema_snapshot)
    return True


def read_explorer(
    db: Session, user: User | None, term_id: int, view: LineageView = "local"
) -> ExplorerGraph:
    # The existing Explorer keeps its product/consumer expansion and inspector contract.
    result = _read_business_graph(db, user, term_id, view=view)
    assert isinstance(result, ExplorerGraph)
    result.lineage_view = view
    result.selected_business_id = f"business:{term_id}"
    # Branch membership follows directed recorded edges, never domain/name equality.
    for business in [node for node in result.nodes if node.lane == "business"]:
        reached = {business.id}
        for _ in result.nodes:
            next_ids = {
                edge.target
                for edge in result.edges
                if edge.source in reached and edge.relationship != "imported_into"
            } - reached
            if not next_ids:
                break
            reached.update(next_ids)
        for node in result.nodes:
            if node.id in reached:
                node.branch_ids.append(business.id)
    return result


def _business_scope(
    db: Session, user: User | None, selected: BusinessTerm, view: LineageView
) -> tuple[ExplorerNode, dict[str, ExplorerNode], dict[str, ExplorerEdge], set[int]]:
    # One checked bulk read supplies authoritative governance and each readable local identity.
    authority_id = selected.referenced_business_concept_id or selected.id
    statement = (
        select(BusinessTerm, Glossary, Domain, User)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .join(Domain, Domain.id == Glossary.domain_id)
        .outerjoin(User, User.id == BusinessTerm.business_term_owner_id)
        .where(
            (BusinessTerm.id == authority_id)
            | (BusinessTerm.referenced_business_concept_id == authority_id),
            reference_visibility_clause(user),
        )
        .options(joinedload(BusinessTerm.referenced_concept))
        .order_by(Domain.name, Glossary.name, BusinessTerm.id)
        .limit(MAX_ROWS + 1)
    )
    visibility = (
        PublicVisibility().clause("business_term")
        if user is None
        else visibility_clause(user)
    )
    if visibility is not None:
        statement = statement.where(visibility)
    rows = _bounded(db.execute(statement).unique())
    authority = next(row for row in rows if row.BusinessTerm.id == authority_id)
    source, source_collection, source_domain, owner = authority
    origin = BusinessConceptOrigin(
        collection=SourceCollection.model_validate(
            source_collection, from_attributes=True
        ),
        data_domain=SourceCollection.model_validate(
            source_domain, from_attributes=True
        ),
        owner=BusinessOriginOwner(
            id=owner.id,
            display_name=f"{owner.firstname or ''} {owner.lastname or ''}".strip()
            or owner.username,
        ),
        archived=source.archived,
    )
    adoptions = {
        collection.id: SourceCollection(id=collection.id, name=collection.name)
        for term, collection, _, _ in rows
        if term.id != authority_id
    }
    nodes: dict[str, ExplorerNode] = {}
    edges: dict[str, ExplorerEdge] = {}
    for term, collection, domain, _ in rows:
        if view == "local" and term.id not in {selected.id, authority_id}:
            continue
        imported = term.referenced_business_concept_id is not None
        node = ExplorerNode(
            id=f"business:{term.id}",
            object_id=term.id,
            kind=term.kind,
            lane="business",
            name=term.name,
            definition=term.definition,
            context=collection.name,
            domain=domain.name,
            owner=origin.owner.display_name,
            status=term.status,
            archived=term.archived,
            route=f"business-terms/{term.id}",
            collection=SourceCollection(id=collection.id, name=collection.name),
            data_domain=SourceCollection(id=domain.id, name=domain.name),
            is_imported=imported,
            referenced_business_concept_id=term.referenced_business_concept_id,
            origin=origin if imported else None,
            adopted_collections=list(adoptions.values()) if not imported else [],
        )
        nodes[node.id] = node
        if imported:
            _connect(
                edges,
                f"business:{authority_id}",
                node.id,
                "imported_into",
                "Explicit referenced_business_concept_id pointer to the authoritative concept",
            )
    identities = (
        {node.object_id for node in nodes.values()}
        if view == "cross_domain"
        else {selected.id}
    )
    return nodes[f"business:{authority_id}"], nodes, edges, identities


def _read_business_graph(
    db: Session,
    user: User | None,
    term_id: int,
    *,
    _linkage: _LinkageProjection | None = None,
    view: LineageView = "local",
) -> ExplorerGraph | BusinessLinkageResponse:
    # Collection visibility is checked before any related context or counts are read.
    if user is None:
        catalogue = PublicCatalogue(db)
        term = catalogue.record(BusinessTerm, "business_term", term_id)
        if term.referenced_business_concept_id is not None:
            catalogue.require("business_term", term.referenced_business_concept_id)
    else:
        term = readable_term(db, term_id, user)
    if term.kind not in ("business_object", "business_attribute"):
        subject = "Business linkage" if _linkage is not None else "Data Explorer"
        raise HTTPException(
            422, f"{subject} supports Business Objects and Business Attributes"
        )
    collection = db.get(Glossary, term.glossary_id)
    root = ExplorerNode(
        id=f"business:{term.id}",
        object_id=term.id,
        kind=term.kind,
        lane="business",
        name=term.name,
        definition=term.definition,
        context=collection.name if collection else None,
        status=term.status,
        route=f"business-terms/{term.id}",
    )
    if _linkage is not None:
        _linkage.add_node(
            root,
            collection=BusinessLinkageCollection(id=collection.id, name=collection.name)
            if collection
            else None,
        )
    nodes = {root.id: root}
    edges: dict[str, ExplorerEdge] = {}
    term_ids = {term.id}
    if _linkage is None:
        root, nodes, edges, term_ids = _business_scope(db, user, term, view)

    connect = partial(_connect, edges)

    # Published ancestors are mandatory: hidden logical intermediates never create shortcuts.
    if term.kind == "business_object":
        rows = db.execute(
            select(LogicalEntity, LogicalDataModel, BusinessObjectLogicalEntityMapping)
            .join(
                LogicalDataModel,
                LogicalDataModel.id == LogicalEntity.logical_data_model_id,
            )
            .join(
                BusinessObjectLogicalEntityMapping,
                BusinessObjectLogicalEntityMapping.logical_entity_id
                == LogicalEntity.id,
            )
            .where(
                BusinessObjectLogicalEntityMapping.business_term_id.in_(term_ids),
                BusinessObjectLogicalEntityMapping.status == "active",
                LogicalEntity.status == "published",
                LogicalDataModel.status == "published",
            )
            .order_by(LogicalEntity.id)
            .limit(MAX_ROWS + 1)
        )
        for entity, model, mapping in _bounded(rows):
            node = ExplorerNode(
                id=f"logical_entity:{entity.id}",
                object_id=entity.id,
                kind="logical_entity",
                lane="logical",
                name=entity.name,
                definition=entity.definition,
                context=model.name,
                status=entity.status,
                route=f"logical-data-models/{model.id}/entities",
            )
            nodes[node.id] = node
            if _linkage is not None:
                _linkage.add_node(node, code=entity.code, model=model)
                _linkage.add_mapping(
                    f"business:{mapping.business_term_id}",
                    node.id,
                    "represented_by",
                    mapping.__tablename__,
                    mapping.id,
                    mapping.mapping_type,
                )
            connect(
                f"business:{mapping.business_term_id}",
                node.id,
                "represented_by",
                "Active Business Object–Logical Entity mapping",
            )
        implementation = select(
            LogicalEntityAssetMapping.logical_entity_id,
            LogicalEntityAssetMapping.asset_id,
            LogicalEntityAssetMapping.id,
            LogicalEntityAssetMapping.mapping_type,
        ).where(
            LogicalEntityAssetMapping.logical_entity_id.in_(
                [n.object_id for n in nodes.values() if n.lane == "logical"]
            ),
            LogicalEntityAssetMapping.status == "active",
        )
        prefix = "logical_entity"
    else:
        rows = db.execute(
            select(
                LogicalAttribute,
                LogicalEntity,
                LogicalDataModel,
                LogicalDataType,
                BusinessAttributeLogicalAttributeMapping,
            )
            .join(LogicalEntity, LogicalEntity.id == LogicalAttribute.logical_entity_id)
            .join(
                LogicalDataModel,
                LogicalDataModel.id == LogicalEntity.logical_data_model_id,
            )
            .outerjoin(
                LogicalDataType,
                (LogicalDataType.id == LogicalAttribute.logical_data_type_id)
                & (LogicalDataType.logical_data_model_id == LogicalDataModel.id),
            )
            .join(
                BusinessAttributeLogicalAttributeMapping,
                BusinessAttributeLogicalAttributeMapping.logical_attribute_id
                == LogicalAttribute.id,
            )
            .where(
                BusinessAttributeLogicalAttributeMapping.business_term_id.in_(term_ids),
                BusinessAttributeLogicalAttributeMapping.status == "active",
                LogicalAttribute.status == "published",
                LogicalEntity.status == "published",
                LogicalDataModel.status == "published",
            )
            .order_by(LogicalAttribute.id)
            .limit(MAX_ROWS + 1)
        )
        for attribute, entity, model, declared_type, mapping in _bounded(rows):
            node = ExplorerNode(
                id=f"logical_attribute:{attribute.id}",
                object_id=attribute.id,
                kind="logical_attribute",
                lane="logical",
                name=attribute.name,
                definition=attribute.definition,
                context=model.name,
                parent=entity.name,
                data_type=display_type(
                    attribute.data_type
                    or (declared_type.name if declared_type else None),
                    attribute.length,
                    attribute.precision,
                    attribute.scale,
                ),
                status=attribute.status,
                route=f"logical-data-models/{model.id}/attributes",
            )
            nodes[node.id] = node
            if _linkage is not None:
                _linkage.add_node(node, code=attribute.code, model=model, entity=entity)
                _linkage.add_mapping(
                    f"business:{mapping.business_term_id}",
                    node.id,
                    "represented_by",
                    mapping.__tablename__,
                    mapping.id,
                    mapping.mapping_type,
                )
            connect(
                f"business:{mapping.business_term_id}",
                node.id,
                "represented_by",
                "Active Business Attribute–Logical Attribute mapping",
            )
        implementation = select(
            LogicalAttributeAssetMapping.logical_attribute_id,
            LogicalAttributeAssetMapping.asset_id,
            LogicalAttributeAssetMapping.id,
            LogicalAttributeAssetMapping.mapping_type,
        ).where(
            LogicalAttributeAssetMapping.logical_attribute_id.in_(
                [n.object_id for n in nodes.values() if n.lane == "logical"]
            ),
            LogicalAttributeAssetMapping.status == "active",
        )
        prefix = "logical_attribute"
    # The catalogue has canonical Table/View and Column types; arbitrary custom labels do not establish level.
    implementation = (
        implementation.join(
            Asset,
            Asset.id
            == (
                LogicalEntityAssetMapping.asset_id
                if term.kind == "business_object"
                else LogicalAttributeAssetMapping.asset_id
            ),
        )
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .where(
            AssetType.code.in_(
                ("table", "view", "collection")
                if term.kind == "business_object"
                else ("column", "field")
            )
        )
    )
    implementations = _bounded(
        db.execute(
            implementation.order_by("asset_id")
            .limit(MAX_ROWS + 1)
            .execution_options(include_excluded_assets=True)
        )
    )
    return _expand_physical_graph(
        db,
        root,
        nodes,
        edges,
        [
            (logical, asset, identity, mapping)
            for logical, asset, identity, mapping in implementations
        ],
        prefix,
        term.kind == "business_object",
        _linkage,
        public_only=user is None,
    )


def _connect(
    edges: dict[str, ExplorerEdge],
    source: str,
    target: str,
    relationship: Relationship,
    evidence: str,
) -> None:
    # Stable endpoints retain the same relationship identities for every starting subject.
    identity = f"{relationship}:{source}:{target}"
    edges[identity] = ExplorerEdge(
        id=identity,
        source=source,
        target=target,
        relationship=relationship,
        evidence=evidence,
    )


def _expand_physical_graph(
    db: Session,
    root: ExplorerNode,
    nodes: dict[str, ExplorerNode],
    edges: dict[str, ExplorerEdge],
    implementations: list[tuple[int, int, int, str]],
    prefix: str,
    object_level: bool,
    _linkage: _LinkageProjection | None = None,
    *,
    product_filters: set[int] | None = None,
    use_case_filter: int | None = None,
    included_asset_ids: set[int] | None = None,
    included_memberships: dict[int, set[int]] | None = None,
    declared_memberships: dict[int, set[int] | None] | None = None,
    implementation_sources: list[str] | None = None,
    public_only: bool = False,
) -> ExplorerGraph | BusinessLinkageResponse:
    # Business, Logical and Product starting subjects share all implementation, membership and consumption rules.
    connect = partial(_connect, edges)
    asset_ids = {row[1] for row in implementations} | (included_asset_ids or set())
    # Containment is evidenced only by the canonical contains relationship, never names.
    parents = _bounded(
        db.execute(
            select(AssetRelationship.target_asset_id, AssetRelationship.source_asset_id)
            .join(AssetRelationshipType)
            .join(Asset, Asset.id == AssetRelationship.source_asset_id)
            .join(AssetType, AssetType.id == Asset.asset_type_id)
            .where(
                AssetRelationship.target_asset_id.in_(asset_ids),
                AssetRelationshipType.code == "contains",
                AssetType.code.in_(("table", "view", "collection")),
            )
            .order_by(AssetRelationship.id)
            .limit(MAX_ROWS + 1)
            .execution_options(include_excluded_assets=True)
        )
    )
    all_asset_ids = asset_ids | {row[1] for row in parents}
    assets = {
        asset.id: asset
        for asset in db.scalars(
            select(Asset)
            .where(Asset.id.in_(all_asset_ids))
            .options(joinedload(Asset.asset_type), joinedload(Asset.source_system))
            .execution_options(include_excluded_assets=True)
        )
    }
    data_types = _asset_data_types(db, all_asset_ids)

    def add_asset(identity: int) -> str:
        # Inspector fields use the same readable physical records as the traversal.
        asset = assets[identity]
        key = f"asset:{identity}"
        parent_names = [
            assets[p].name for c, p in parents if c == identity and p in assets
        ]
        nodes[key] = ExplorerNode(
            id=key,
            object_id=identity,
            kind=asset.asset_type.code,
            lane="physical",
            name=asset.display_name or asset.name,
            definition=asset.description,
            qualified_name=asset.external_qualified_name,
            status=asset.status,
            parent=", ".join(parent_names) or None,
            source_system=asset.source_system.name if asset.source_system else None,
            data_type=data_types.get(identity),
            route=f"assets/{identity}",
        )
        return key

    if root.lane == "physical":
        add_asset(root.object_id)
    # Rooted Product scopes retain included Assets without implying that Assets belong directly to a Use Case.
    for product_id, identities in sorted((included_memberships or {}).items()):
        for identity in sorted(identities):
            if identity in assets:
                _connect(
                    edges,
                    add_asset(identity),
                    f"product:{product_id}",
                    "included_in",
                    "Published declaration explicitly includes this Asset"
                    if (declared_memberships or {}).get(product_id) is not None
                    else "Explicit Asset membership in this Data Product entry",
                )
    for implementation_index, (
        logical_id,
        asset_id,
        mapping_id,
        mapping_type,
    ) in enumerate(implementations):
        if asset_id in assets:
            connect(
                implementation_sources[implementation_index]
                if implementation_sources is not None
                else f"{prefix}:{logical_id}",
                add_asset(asset_id),
                "implemented_by",
                "Active logical–physical implementation mapping",
            )
            if _linkage is not None:
                key = f"asset:{asset_id}"
                _linkage.add_node(
                    nodes[key],
                    asset=assets[asset_id],
                    parents=[
                        assets[p] for c, p in parents if c == asset_id and p in assets
                    ],
                )
                _linkage.add_mapping(
                    f"{prefix}:{logical_id}",
                    key,
                    "implemented_by",
                    LogicalEntityAssetMapping.__tablename__
                    if object_level
                    else LogicalAttributeAssetMapping.__tablename__,
                    mapping_id,
                    mapping_type,
                )
    if _linkage is not None:
        # Containment supplies context only; no parent becomes a graph node or implied mapping.
        contains_id = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        if contains_id is not None and asset_ids:
            contexts = _resolve_hierarchy_contexts(
                db,
                {
                    identity: assets[identity]
                    for identity in asset_ids
                    if identity in assets
                },
                contains_id,
                row_limit=MAX_ROWS,
                extra_contexts=("database",),
            )
            for identity, context in contexts.items():
                node = _linkage.nodes[f"asset:{identity}"]
                for field_name in ("database", "catalog", "schema"):
                    parent = context[field_name]
                    value = (
                        LineageAssetContext(
                            id=parent.id,
                            name=parent.name,
                            display_name=parent.display_name,
                        )
                        if parent
                        else None
                    )
                    setattr(
                        node,
                        "schema_context" if field_name == "schema" else field_name,
                        value,
                    )
        return _linkage.response(root.id)
    # Memberships retain the exact major-version catalogue entry; published scope cannot be expanded by drift.
    memberships = _bounded(
        db.execute(
            select(DataProductAsset, DataProduct, DataProductRelease, Domain, User)
            .join(DataProduct, DataProduct.id == DataProductAsset.data_product_id)
            .outerjoin(
                DataProductRelease,
                (DataProductRelease.data_product_id == DataProduct.id)
                & (DataProductRelease.version == DataProduct.current_published_version),
            )
            .join(Domain, Domain.id == DataProduct.domain_id)
            .outerjoin(User, User.id == DataProduct.data_product_owner_id)
            .where(
                DataProductAsset.asset_id.in_(all_asset_ids),
                PublicVisibility().clause("data_product") if public_only else true(),
                DataProduct.id.in_(product_filters)
                if product_filters is not None
                else true(),
            )
            .order_by(DataProductAsset.id)
            .limit(MAX_ROWS + 1)
        )
    )
    for membership, product, release, domain, owner in memberships:
        anchor = membership.asset_id
        declared = snapshot_asset_ids(release.schema_snapshot) if release else None
        if declared is not None and anchor not in declared:
            continue
        sources: list[tuple[int, str]] = []
        if anchor in asset_ids:
            sources.append(
                (anchor, "Explicit Asset membership in this Data Product entry")
            )
        for column, table in parents:
            if (
                table != anchor
                or assets.get(column) is None
                or assets[column].asset_type.code not in {"column", "field"}
            ):
                continue
            if not parent_membership_allowed(release, column, table):
                continue
            if declared is not None and column in declared:
                sources.append(
                    (column, "Published declaration explicitly includes this column")
                )
            else:
                connect(
                    add_asset(column),
                    add_asset(table),
                    "column_of",
                    "Explicit contains relationship; product includes the parent table. Column exposure is not specified.",
                )
                sources.append(
                    (
                        table,
                        "Product includes the parent table; individual column exposure is not specified",
                    )
                )
        if not sources:
            continue
        key = f"product:{product.id}"
        nodes[key] = _product_node(product, domain, owner)
        for source, evidence in sources:
            connect(add_asset(source), key, "included_in", evidence)
    # Registered consumption belongs to exact reachable Product entries, never their whole family.
    product_ids = [
        node.object_id
        for node in nodes.values()
        if node.kind == "data_product" and node.lane == "product"
    ]
    consumption = (
        _bounded(
            db.execute(
                select(DataProductUseCase.data_product_id, UseCase, Domain, User)
                .join(UseCase, UseCase.id == DataProductUseCase.use_case_id)
                .join(Domain, Domain.id == UseCase.domain_id)
                .outerjoin(User, User.id == UseCase.use_case_owner_id)
                .where(
                    DataProductUseCase.data_product_id.in_(product_ids),
                    UseCase.id == use_case_filter
                    if use_case_filter is not None
                    else true(),
                )
                .order_by(DataProductUseCase.data_product_id, UseCase.id)
                .limit(MAX_ROWS + 1)
            )
        )
        if product_ids
        else []
    )
    for product_id, case, domain, owner in consumption:
        # Human catalogue readers can read every Use Case lifecycle state, as in Asset Linkage.
        key = f"use_case:{case.id}"
        nodes[key] = _use_case_node(case, domain, owner)
        connect(
            f"product:{product_id}",
            key,
            "consumed_by",
            "Explicit registered Data Product–Use Case association; registration does not prove actual data access",
        )
    if len(nodes) > MAX_NODES or len(edges) > MAX_EDGES:
        raise HTTPException(
            422, "Data Explorer exceeds the display limit (200 nodes / 400 edges)."
        )
    return ExplorerGraph(
        root_id=root.id,
        root_kind=cast(
            Literal[
                "business_object",
                "business_attribute",
                "logical_entity",
                "logical_attribute",
                "data_product",
                "use_case",
                "asset",
            ],
            "asset" if root.lane == "physical" else root.kind,
        ),
        root_object_id=root.object_id,
        nodes=list(nodes.values()),
        edges=list(edges.values()),
        counts_by_kind={
            kind: sum(n.kind == kind for n in nodes.values())
            for kind in sorted({n.kind for n in nodes.values()})
        },
        counts={
            lane: sum(n.lane == lane for n in nodes.values())
            for lane in ("business", "logical", "physical", "product", "use_case")
        },
    )


def read_logical_explorer(
    db: Session,
    user: User | None,
    model_id: int,
    entity_id: int | None = None,
    attribute_id: int | None = None,
) -> ExplorerGraph:
    # Verify every ancestor in the requested model before reading mappings or contextual names.
    if (entity_id is None) == (attribute_id is None):
        raise HTTPException(
            422, "Choose exactly one Logical Entity or Logical Attribute"
        )
    entity = db.scalar(
        select(LogicalEntity)
        .join(LogicalDataModel)
        .where(
            LogicalDataModel.id == model_id,
            LogicalDataModel.status == "published",
            LogicalEntity.status == "published",
            LogicalEntity.id == entity_id
            if entity_id is not None
            else LogicalEntity.id
            == select(LogicalAttribute.logical_entity_id)
            .where(
                LogicalAttribute.id == attribute_id,
                LogicalAttribute.status == "published",
            )
            .scalar_subquery(),
        )
        .options(joinedload(LogicalEntity.logical_data_model))
    )
    if entity is None:
        raise HTTPException(404, "Logical concept not found")
    model = entity.logical_data_model
    attribute = (
        db.get(LogicalAttribute, attribute_id) if attribute_id is not None else None
    )
    if attribute_id is not None and attribute is None:
        raise HTTPException(404, "Logical concept not found")
    kind: Literal["logical_entity", "logical_attribute"] = (
        "logical_attribute" if attribute else "logical_entity"
    )
    declared_type = (
        db.get(LogicalDataType, attribute.logical_data_type_id)
        if attribute and attribute.logical_data_type_id
        else None
    )
    root = ExplorerNode(
        id=f"{kind}:{attribute.id if attribute else entity.id}",
        object_id=attribute.id if attribute else entity.id,
        kind=kind,
        lane="logical",
        name=attribute.name if attribute else entity.name,
        definition=attribute.definition if attribute else entity.definition,
        context=model.name,
        parent=entity.name if attribute else None,
        data_type=display_type(
            attribute.data_type
            or (
                declared_type.name
                if declared_type and declared_type.logical_data_model_id == model_id
                else None
            ),
            attribute.length,
            attribute.precision,
            attribute.scale,
        )
        if attribute
        else None,
        status="published",
        route=f"logical-data-models/{model_id}/attributes?entity={entity.id}",
    )
    nodes = {root.id: root}
    edges: dict[str, ExplorerEdge] = {}
    # Private Collections are filtered in SQL, including context and counts, without per-Term reads.
    visibility = (
        PublicVisibility().clause("business_term")
        if user is None
        else visibility_clause(user)
    )
    if attribute:
        representation = (
            select(BusinessTerm, Glossary)
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .join(
                BusinessAttributeLogicalAttributeMapping,
                BusinessAttributeLogicalAttributeMapping.business_term_id
                == BusinessTerm.id,
            )
            .where(
                BusinessAttributeLogicalAttributeMapping.logical_attribute_id
                == attribute.id,
                BusinessAttributeLogicalAttributeMapping.status == "active",
                BusinessTerm.kind == "business_attribute",
            )
        )
        implementation = (
            select(
                LogicalAttributeAssetMapping.logical_attribute_id,
                LogicalAttributeAssetMapping.asset_id,
                LogicalAttributeAssetMapping.id,
                LogicalAttributeAssetMapping.mapping_type,
            )
            .where(
                LogicalAttributeAssetMapping.logical_attribute_id == attribute.id,
                LogicalAttributeAssetMapping.status == "active",
            )
            .join(Asset, Asset.id == LogicalAttributeAssetMapping.asset_id)
        )
    else:
        representation = (
            select(BusinessTerm, Glossary)
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .join(
                BusinessObjectLogicalEntityMapping,
                BusinessObjectLogicalEntityMapping.business_term_id == BusinessTerm.id,
            )
            .where(
                BusinessObjectLogicalEntityMapping.logical_entity_id == entity.id,
                BusinessObjectLogicalEntityMapping.status == "active",
                BusinessTerm.kind == "business_object",
            )
        )
        implementation = (
            select(
                LogicalEntityAssetMapping.logical_entity_id,
                LogicalEntityAssetMapping.asset_id,
                LogicalEntityAssetMapping.id,
                LogicalEntityAssetMapping.mapping_type,
            )
            .where(
                LogicalEntityAssetMapping.logical_entity_id == entity.id,
                LogicalEntityAssetMapping.status == "active",
            )
            .join(Asset, Asset.id == LogicalEntityAssetMapping.asset_id)
        )
    representation = representation.where(reference_visibility_clause(user))
    if visibility is not None:
        representation = representation.where(visibility)
    for term, collection in _bounded(
        db.execute(representation.order_by(BusinessTerm.id).limit(MAX_ROWS + 1))
    ):
        node = ExplorerNode(
            id=f"business:{term.id}",
            object_id=term.id,
            kind=term.kind,
            lane="business",
            name=term.name,
            definition=term.definition,
            context=collection.name,
            status=term.status,
            route=f"business-terms/{term.id}",
        )
        nodes[node.id] = node
        _connect(
            edges,
            node.id,
            root.id,
            "represented_by",
            "Active explicit business–logical representation mapping",
        )
    # Parent relationships never create implementation assertions or expand sibling logical concepts.
    implementation = implementation.join(
        AssetType, AssetType.id == Asset.asset_type_id
    ).where(
        AssetType.code.in_(
            ("column", "field") if attribute else ("table", "view", "collection")
        )
    )
    implementations = _bounded(
        db.execute(
            implementation.order_by("asset_id")
            .limit(MAX_ROWS + 1)
            .execution_options(include_excluded_assets=True)
        )
    )
    result = _expand_physical_graph(
        db,
        root,
        nodes,
        edges,
        [
            (logical, asset, identity, mapping)
            for logical, asset, identity, mapping in implementations
        ],
        kind,
        attribute is None,
        public_only=user is None,
    )
    assert isinstance(result, ExplorerGraph)
    return result


def _product_node(
    product: DataProduct, domain: Domain, owner: User | None
) -> ExplorerNode:
    # Exact catalogue identity carries its own version, domain and accountable owner.
    return ExplorerNode(
        id=f"product:{product.id}",
        object_id=product.id,
        kind="data_product",
        lane="product",
        name=product.name,
        definition=product.definition,
        status=product.status,
        version=product.current_published_version
        or product.proposed_version
        or f"Major {product.major_version} (unpublished)",
        context=product.environment,
        domain=domain.name,
        owner=(
            f"{owner.firstname or ''} {owner.lastname or ''}".strip() or owner.username
        )
        if owner
        else None,
        route=f"products/{product.id}",
    )


def _add_business_representations(
    db: Session,
    user: User | None,
    nodes: dict[str, ExplorerNode],
    edges: dict[str, ExplorerEdge],
    entity_ids: set[int],
    attribute_ids: set[int],
) -> None:
    # Reverse representation stays level-preserving and filters private Collections in the same SQL read.
    visibility = (
        PublicVisibility().clause("business_term")
        if user is None
        else visibility_clause(user)
    )
    statements = [
        (
            "logical_entity",
            entity_ids,
            select(
                BusinessTerm,
                Glossary,
                BusinessObjectLogicalEntityMapping.logical_entity_id,
            )
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .join(
                BusinessObjectLogicalEntityMapping,
                BusinessObjectLogicalEntityMapping.business_term_id == BusinessTerm.id,
            )
            .where(
                BusinessTerm.kind == "business_object",
                BusinessObjectLogicalEntityMapping.status == "active",
                BusinessObjectLogicalEntityMapping.logical_entity_id.in_(entity_ids),
            ),
        ),
        (
            "logical_attribute",
            attribute_ids,
            select(
                BusinessTerm,
                Glossary,
                BusinessAttributeLogicalAttributeMapping.logical_attribute_id,
            )
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .join(
                BusinessAttributeLogicalAttributeMapping,
                BusinessAttributeLogicalAttributeMapping.business_term_id
                == BusinessTerm.id,
            )
            .where(
                BusinessTerm.kind == "business_attribute",
                BusinessAttributeLogicalAttributeMapping.status == "active",
                BusinessAttributeLogicalAttributeMapping.logical_attribute_id.in_(
                    attribute_ids
                ),
            ),
        ),
    ]
    for prefix, identities, statement in statements:
        if not identities:
            continue
        statement = statement.where(reference_visibility_clause(user))
        if visibility is not None:
            statement = statement.where(visibility)
        for term, collection, logical_id in _bounded(
            db.execute(statement.order_by(BusinessTerm.id).limit(MAX_ROWS + 1))
        ):
            node = ExplorerNode(
                id=f"business:{term.id}",
                object_id=term.id,
                kind=term.kind,
                lane="business",
                name=term.name,
                definition=term.definition,
                context=collection.name,
                status=term.status,
                route=f"business-terms/{term.id}",
            )
            nodes[node.id] = node
            _connect(
                edges,
                node.id,
                f"{prefix}:{logical_id}",
                "represented_by",
                "Active explicit business–logical representation mapping",
            )


def read_product_explorer(
    db: Session, user: User | None, product_id: int
) -> ExplorerGraph:
    # Resolve this exact major entry and release; never substitute its latest sibling.
    product = (
        PublicCatalogue(db).record(DataProduct, "data_product", product_id)
        if user is None
        else readable_product(product_id, db, user)
    )
    domain = db.get(Domain, product.domain_id)
    assert domain is not None
    owner = db.get(User, product.data_product_owner_id)
    root = _product_node(product, domain, owner)
    release = (
        db.scalar(
            select(DataProductRelease).where(
                DataProductRelease.data_product_id == product.id,
                DataProductRelease.version == product.current_published_version,
            )
        )
        if product.current_published_version
        else None
    )
    return _read_product_scope_graph(
        db, user, root, [(product, release, domain, owner)]
    )


def _use_case_node(case: UseCase, domain: Domain, owner: User | None) -> ExplorerNode:
    # Use Case identity and accountable context are identical for every starting subject.
    return ExplorerNode(
        id=f"use_case:{case.id}",
        object_id=case.id,
        kind="use_case",
        lane="use_case",
        name=case.name,
        definition=case.description,
        business_objective=case.business_objective,
        status=case.status,
        context=case.type,
        domain=domain.name,
        owner=(
            f"{owner.firstname or ''} {owner.lastname or ''}".strip() or owner.username
        )
        if owner
        else None,
        route=f"use-cases/{case.id}",
    )


def read_use_case_explorer(
    db: Session, user: User | None, use_case_id: int
) -> ExplorerGraph:
    # Explicit registration provides catalogue evidence; contracts and actual usage are separate concerns.
    if user is None:
        case = PublicCatalogue(db).record(UseCase, "use_case", use_case_id)
    else:
        case = read_use_case(use_case_id, db, user)
    domain = db.get(Domain, case.domain_id)
    assert domain is not None
    root = _use_case_node(case, domain, db.get(User, case.use_case_owner_id))
    rows = _bounded(
        db.execute(
            select(DataProduct, DataProductRelease, Domain, User)
            .join(
                DataProductUseCase, DataProductUseCase.data_product_id == DataProduct.id
            )
            .outerjoin(
                DataProductRelease,
                (DataProductRelease.data_product_id == DataProduct.id)
                & (DataProductRelease.version == DataProduct.current_published_version),
            )
            .join(Domain, Domain.id == DataProduct.domain_id)
            .outerjoin(User, User.id == DataProduct.data_product_owner_id)
            .where(
                DataProductUseCase.use_case_id == case.id,
                PublicVisibility().clause("data_product") if user is None else true(),
            )
            .order_by(DataProduct.id)
            .limit(MAX_ROWS + 1)
        )
    )
    return _read_product_scope_graph(
        db,
        user,
        root,
        [(product, release, domain, owner) for product, release, domain, owner in rows],
        use_case_id=case.id,
    )


def _read_product_scope_graph(
    db: Session,
    user: User | None,
    root: ExplorerNode,
    products: list[tuple[DataProduct, DataProductRelease | None, Domain, User | None]],
    *,
    use_case_id: int | None = None,
) -> ExplorerGraph:
    # Product and Use Case roots share one bulk traversal, keeping each exact Product's declaration scope separate.
    nodes = {root.id: root}
    edges: dict[str, ExplorerEdge] = {}
    scopes: dict[int, set[int]] = {}
    declarations: dict[int, set[int] | None] = {}
    releases: dict[int, DataProductRelease | None] = {}
    for product, release, domain, owner in products:
        nodes[f"product:{product.id}"] = _product_node(product, domain, owner)
        releases[product.id] = release
        declarations[product.id] = (
            snapshot_asset_ids(release.schema_snapshot) if release else None
        )
        scopes[product.id] = set(declarations[product.id] or [])
    # Only unpublished entries need mutable membership; managed publications retain their authoritative Asset IDs.
    unpublished = [
        identity
        for identity, declaration in declarations.items()
        if declaration is None
    ]
    memberships = (
        _bounded(
            db.execute(
                select(DataProductAsset.data_product_id, DataProductAsset.asset_id)
                .where(DataProductAsset.data_product_id.in_(unpublished))
                .order_by(DataProductAsset.data_product_id, DataProductAsset.id)
                .limit(MAX_ROWS + 1)
            )
        )
        if unpublished
        else []
    )
    for product_id, asset_id in memberships:
        scopes[product_id].add(asset_id)
    included: set[int] = set()
    for scope in scopes.values():
        included.update(scope)
        _bounded(included)
    # Table registration offers a parent-table path only for explicitly mapped, published logical columns.
    parent_asset, parent_type = aliased(Asset), aliased(AssetType)
    parent_pairs = _bounded(
        db.execute(
            select(AssetRelationship.target_asset_id, AssetRelationship.source_asset_id)
            .join(parent_asset, parent_asset.id == AssetRelationship.source_asset_id)
            .join(parent_type, parent_type.id == parent_asset.asset_type_id)
            .join(
                AssetRelationshipType,
                AssetRelationshipType.id == AssetRelationship.relationship_type_id,
            )
            .join(Asset, Asset.id == AssetRelationship.target_asset_id)
            .join(AssetType, AssetType.id == Asset.asset_type_id)
            .join(
                LogicalAttributeAssetMapping,
                LogicalAttributeAssetMapping.asset_id == Asset.id,
            )
            .join(
                LogicalAttribute,
                LogicalAttribute.id
                == LogicalAttributeAssetMapping.logical_attribute_id,
            )
            .join(LogicalEntity, LogicalEntity.id == LogicalAttribute.logical_entity_id)
            .join(
                LogicalDataModel,
                LogicalDataModel.id == LogicalEntity.logical_data_model_id,
            )
            .where(
                AssetRelationship.source_asset_id.in_(included),
                parent_type.code.in_(("table", "view", "collection")),
                AssetRelationshipType.code == "contains",
                AssetType.code.in_(("column", "field")),
                LogicalAttributeAssetMapping.status == "active",
                LogicalAttribute.status == "published",
                LogicalEntity.status == "published",
                LogicalDataModel.status == "published",
            )
            .order_by(AssetRelationship.id)
            .limit(MAX_ROWS + 1)
            .execution_options(include_excluded_assets=True)
        )
    )
    eligible = included | {
        column
        for column, table in parent_pairs
        if any(
            table in scope
            and parent_membership_allowed(releases[identity], column, table)
            for identity, scope in scopes.items()
        )
    }
    implementations, sources = _add_physical_semantics(
        db, user, nodes, edges, included, eligible
    )
    # The shared downstream traversal accepts both logical levels for a Product starting subject.
    result = _expand_physical_graph(
        db,
        root,
        nodes,
        edges,
        implementations,
        "",
        False,
        product_filters=set(scopes),
        use_case_filter=use_case_id,
        included_asset_ids=included,
        included_memberships=scopes,
        declared_memberships=declarations,
        implementation_sources=sources,
        public_only=user is None,
    )
    assert isinstance(result, ExplorerGraph)
    return result


def _add_physical_semantics(
    db: Session,
    user: User | None,
    nodes: dict[str, ExplorerNode],
    edges: dict[str, ExplorerEdge],
    included: set[int],
    eligible: set[int],
) -> tuple[list[tuple[int, int, int, str]], list[str]]:
    # Asset and Product visits reuse the same published, level-preserving reverse mapping reads.
    implementations: list[tuple[int, int, int, str]] = []
    sources: list[str] = []
    entity_ids: set[int] = set()
    attribute_ids: set[int] = set()
    # Each semantic level uses a bulk implementation query and published ancestors, without sibling expansion.
    entity_rows = _bounded(
        db.execute(
            select(LogicalEntity, LogicalDataModel, LogicalEntityAssetMapping)
            .join(
                LogicalDataModel,
                LogicalDataModel.id == LogicalEntity.logical_data_model_id,
            )
            .join(
                LogicalEntityAssetMapping,
                LogicalEntityAssetMapping.logical_entity_id == LogicalEntity.id,
            )
            .join(Asset, Asset.id == LogicalEntityAssetMapping.asset_id)
            .join(AssetType, AssetType.id == Asset.asset_type_id)
            .where(
                LogicalEntityAssetMapping.asset_id.in_(included),
                LogicalEntityAssetMapping.status == "active",
                LogicalEntity.status == "published",
                LogicalDataModel.status == "published",
                AssetType.code.in_(("table", "view", "collection")),
            )
            .order_by(LogicalEntity.id, LogicalEntityAssetMapping.id)
            .limit(MAX_ROWS + 1)
            .execution_options(include_excluded_assets=True)
        )
    )
    for entity, model, mapping in entity_rows:
        key = f"logical_entity:{entity.id}"
        nodes[key] = ExplorerNode(
            id=key,
            object_id=entity.id,
            kind="logical_entity",
            lane="logical",
            name=entity.name,
            definition=entity.definition,
            context=model.name,
            status=entity.status,
            route=f"logical-data-models/{model.id}/attributes?entity={entity.id}",
        )
        entity_ids.add(entity.id)
        implementations.append(
            (entity.id, mapping.asset_id, mapping.id, mapping.mapping_type)
        )
        sources.append(key)
    attribute_rows = _bounded(
        db.execute(
            select(
                LogicalAttribute,
                LogicalEntity,
                LogicalDataModel,
                LogicalDataType,
                LogicalAttributeAssetMapping,
            )
            .join(LogicalEntity, LogicalEntity.id == LogicalAttribute.logical_entity_id)
            .join(
                LogicalDataModel,
                LogicalDataModel.id == LogicalEntity.logical_data_model_id,
            )
            .outerjoin(
                LogicalDataType,
                (LogicalDataType.id == LogicalAttribute.logical_data_type_id)
                & (LogicalDataType.logical_data_model_id == LogicalDataModel.id),
            )
            .join(
                LogicalAttributeAssetMapping,
                LogicalAttributeAssetMapping.logical_attribute_id
                == LogicalAttribute.id,
            )
            .join(Asset, Asset.id == LogicalAttributeAssetMapping.asset_id)
            .join(AssetType, AssetType.id == Asset.asset_type_id)
            .where(
                LogicalAttributeAssetMapping.asset_id.in_(eligible),
                LogicalAttributeAssetMapping.status == "active",
                LogicalAttribute.status == "published",
                LogicalEntity.status == "published",
                LogicalDataModel.status == "published",
                AssetType.code.in_(("column", "field")),
            )
            .order_by(LogicalAttribute.id, LogicalAttributeAssetMapping.id)
            .limit(MAX_ROWS + 1)
            .execution_options(include_excluded_assets=True)
        )
    )
    for attribute, entity, model, declared_type, mapping in attribute_rows:
        key = f"logical_attribute:{attribute.id}"
        nodes[key] = ExplorerNode(
            id=key,
            object_id=attribute.id,
            kind="logical_attribute",
            lane="logical",
            name=attribute.name,
            definition=attribute.definition,
            context=model.name,
            parent=entity.name,
            data_type=display_type(
                attribute.data_type or (declared_type.name if declared_type else None),
                attribute.length,
                attribute.precision,
                attribute.scale,
            ),
            status=attribute.status,
            route=f"logical-data-models/{model.id}/attributes?entity={entity.id}",
        )
        attribute_ids.add(attribute.id)
        implementations.append(
            (attribute.id, mapping.asset_id, mapping.id, mapping.mapping_type)
        )
        sources.append(key)
    _add_business_representations(db, user, nodes, edges, entity_ids, attribute_ids)
    return implementations, sources


def read_asset_explorer(db: Session, user: User | None, asset_id: int) -> ExplorerGraph:
    # Match authenticated catalogue reads without granting source access or Asset management rights.
    if user is None:
        PublicCatalogue(db).require("data_asset", asset_id)
    elif user.is_disabled:
        raise HTTPException(401, "Not authenticated")
    asset = db.scalar(
        select(Asset)
        .where(Asset.id == asset_id)
        .options(joinedload(Asset.asset_type), joinedload(Asset.source_system))
        .execution_options(include_excluded_assets=True)
    )
    if asset is None:
        raise HTTPException(404, "Asset not found")
    root = ExplorerNode(
        id=f"asset:{asset.id}",
        object_id=asset.id,
        kind=asset.asset_type.code,
        lane="physical",
        name=asset.display_name or asset.name,
        definition=asset.description,
        qualified_name=asset.external_qualified_name,
        status=asset.status,
        source_system=asset.source_system.name if asset.source_system else None,
        data_type=_asset_data_types(db, {asset.id}).get(asset.id),
        route=f"assets/{asset.id}",
    )
    nodes = {root.id: root}
    edges: dict[str, ExplorerEdge] = {}
    # Only this Asset supplies reverse context; sibling implementations and table columns do not expand.
    implementations, sources = _add_physical_semantics(
        db, user, nodes, edges, {asset.id}, {asset.id}
    )
    result = _expand_physical_graph(
        db,
        root,
        nodes,
        edges,
        implementations,
        "",
        False,
        included_asset_ids={asset.id},
        implementation_sources=sources,
        public_only=user is None,
    )
    assert isinstance(result, ExplorerGraph)
    return result
