"""Versioned semantic linkage, distinct from technical data-movement lineage."""

from typing import Literal

from pydantic import BaseModel, Field

from app.assets.lineage_schemas import LineageAssetContext
from app.assets.schemas import AssetTypeSummary
from app.core.http_errors import RequestValidationIssue
from app.logical_data_models.model import LogicalMappingType
from app.logical_data_models.schemas import (
    LogicalDataModelBrowseReference,
    LogicalEntityBrowseReference,
)
from app.source_systems.schemas import SourceSystemSummary

BusinessLinkageKind = Literal[
    "business_object",
    "business_attribute",
    "logical_entity",
    "logical_attribute",
    "table",
    "view",
    "column",
    "collection",
    "field",
]


class BusinessLinkageCollection(BaseModel):
    """Only an already-readable Collection's display identity belongs in linkage."""

    id: int
    name: str


class BusinessLinkageNode(BaseModel):
    """Compact semantic identities and safe context; parents are never implied mappings."""

    id: str
    object_id: int
    kind: BusinessLinkageKind
    lane: Literal["business", "logical", "physical"]
    name: str
    code: str | None = None
    definition: str | None = Field(default=None, max_length=500)
    is_root: bool = False
    status: str | None = None
    collection: BusinessLinkageCollection | None = None
    logical_model: LogicalDataModelBrowseReference | None = None
    parent_entity: LogicalEntityBrowseReference | None = None
    data_type: str | None = None
    asset_type: AssetTypeSummary | None = None
    qualified_name: str | None = None
    source_system: SourceSystemSummary | None = None
    parent_assets: list[LineageAssetContext] = Field(default_factory=list)
    database: LineageAssetContext | None = None
    catalog: LineageAssetContext | None = None
    schema_context: LineageAssetContext | None = Field(
        default=None, serialization_alias="schema"
    )


class BusinessLinkageMapping(BaseModel):
    """The canonical assertion behind an edge, independent of its display direction."""

    table: Literal[
        "business_object_logical_entity_mapping",
        "business_attribute_logical_attribute_mapping",
        "logical_entity_asset_mapping",
        "logical_attribute_asset_mapping",
    ]
    id: int
    mapping_type: LogicalMappingType


class BusinessLinkageEdge(BaseModel):
    id: str
    source: str
    target: str
    relationship: Literal["represented_by", "implemented_by"]
    label: Literal["Represented by", "Implemented by"]
    mapping: BusinessLinkageMapping


class BusinessLinkageSummary(BaseModel):
    """Distinct identities in this complete authorized response, never hidden totals."""

    business_concepts: int
    logical_concepts: int
    physical_implementations: int
    nodes: int
    edges: int
    by_kind: dict[BusinessLinkageKind, int]


class BusinessLinkageCompleteness(BaseModel):
    # A successful result contains every eligible direct mapping, including unimplemented concepts.
    complete: Literal[True] = True
    scope: Literal["authorized_direct_mappings"] = "authorized_direct_mappings"
    context_depth: Literal[3] = 3


class BusinessLinkageLimits(BaseModel):
    nodes: int = 200
    edges: int = 400
    mapping_rows: int = 1000
    context_rows_per_hop: int = 1000


class BusinessLinkageLimit(BaseModel):
    # Limit errors contain configured bounds only, never inaccessible identities or counts.
    code: Literal["business_linkage_limit_exceeded"] = "business_linkage_limit_exceeded"
    message: str = "Business linkage exceeds the complete-result display limits."
    limits: BusinessLinkageLimits


class BusinessLinkageErrorResponse(BaseModel):
    detail: str | BusinessLinkageLimit | list[RequestValidationIssue]


class BusinessLinkageResponse(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    root: BusinessLinkageNode
    nodes: list[BusinessLinkageNode]
    edges: list[BusinessLinkageEdge]
    summary: BusinessLinkageSummary
    completeness: BusinessLinkageCompleteness = Field(
        default_factory=BusinessLinkageCompleteness
    )
    limits: BusinessLinkageLimits = Field(default_factory=BusinessLinkageLimits)


def _example(attribute: bool) -> dict[str, object]:
    # Validated examples show both semantic levels without suggesting parent mappings.
    business_kind = "business_attribute" if attribute else "business_object"
    logical_kind = "logical_attribute" if attribute else "logical_entity"
    physical_kind = "column" if attribute else "table"
    root = BusinessLinkageNode(
        id="business:30",
        object_id=30,
        kind=business_kind,
        lane="business",
        name="Accepted collateral value" if attribute else "Collateral",
        is_root=True,
        collection=BusinessLinkageCollection(id=20, name="Mortgage concepts"),
    )
    logical = BusinessLinkageNode(
        id=f"{logical_kind}:10",
        object_id=10,
        kind=logical_kind,
        lane="logical",
        name="Accepted value" if attribute else "Collateral",
        code="VALUE" if attribute else "COLLATERAL",
        logical_model=LogicalDataModelBrowseReference(
            id=1, name="Mortgage Model", code="MORTGAGE"
        ),
        parent_entity=LogicalEntityBrowseReference(
            id=2, logical_data_model_id=1, name="Collateral", code="COLLATERAL"
        )
        if attribute
        else None,
        data_type="decimal(12,2)" if attribute else None,
    )
    physical = BusinessLinkageNode(
        id="asset:40",
        object_id=40,
        kind=physical_kind,
        lane="physical",
        name="accepted_value" if attribute else "mortgage_collateral",
        asset_type=AssetTypeSummary(
            id=7 if attribute else 5,
            code=physical_kind,
            name=physical_kind.title(),
            icon="columns-3" if attribute else "table-2",
        ),
        parent_assets=[
            LineageAssetContext(
                id=41, name="mortgage_collateral", display_name="Mortgage collateral"
            )
        ]
        if attribute
        else [],
    )
    representation = (
        f"{business_kind}_logical_{'attribute' if attribute else 'entity'}_mapping"
    )
    implementation = f"{logical_kind}_asset_mapping"
    edges = [
        BusinessLinkageEdge(
            id=f"represented_by:{representation}:1",
            source=root.id,
            target=logical.id,
            relationship="represented_by",
            label="Represented by",
            mapping=BusinessLinkageMapping.model_validate(
                {"table": representation, "id": 1, "mapping_type": "EXACT"}
            ),
        ),
        BusinessLinkageEdge(
            id=f"implemented_by:{implementation}:2",
            source=logical.id,
            target=physical.id,
            relationship="implemented_by",
            label="Implemented by",
            mapping=BusinessLinkageMapping.model_validate(
                {"table": implementation, "id": 2, "mapping_type": "EXACT"}
            ),
        ),
    ]
    graph = BusinessLinkageResponse(
        root=root,
        nodes=[root, logical, physical],
        edges=edges,
        summary=BusinessLinkageSummary(
            business_concepts=1,
            logical_concepts=1,
            physical_implementations=1,
            nodes=3,
            edges=2,
            by_kind={business_kind: 1, logical_kind: 1, physical_kind: 1},
        ),
    )
    return {
        "summary": "Business Attribute to column"
        if attribute
        else "Business Object to table",
        "value": graph.model_dump(mode="json", by_alias=True),
    }


BUSINESS_LINKAGE_EXAMPLES = {"object": _example(False), "attribute": _example(True)}
