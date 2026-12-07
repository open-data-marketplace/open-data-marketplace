"""Response models for the read-only term-centered relationship graph."""

from typing import Literal

from pydantic import BaseModel, Field

from app.business_terms.schemas import BusinessTermKind


class GraphNode(BaseModel):
    """A canonical business term, never a predicate or other synthetic node."""

    id: int
    name: str
    kind: BusinessTermKind = Field(
        default="business_term",
        description="The kind of the published business concept.",
    )
    definition_preview: str
    glossary_id: int
    glossary_name: str
    published_revision_id: int
    is_root: bool
    distance_from_root: int | None
    belongs_to_selected_glossary: bool = False
    is_external_context: bool = False
    more_neighbors: int = Field(
        description=(
            "Authorized published assertions incident to this term, in the requested "
            "direction and type filter, that are not part of this response."
        )
    )


class GraphEdge(BaseModel):
    """A canonical published assertion; both endpoints are nodes of the response."""

    id: int = Field(description="The stable relationship id.")
    source_term_id: int
    target_term_id: int
    relationship_type_id: int
    type_key: str
    type_label: str
    type_inverse_label: str | None
    owning_glossary_id: int
    is_critical: bool = Field(
        default=False, description="The target is critical in the source context."
    )
    direction: Literal["outgoing", "incoming", "indirect"] = Field(
        description=(
            "Relative to the root: outgoing when the root is the source, incoming "
            "when the root is the target, otherwise indirect."
        )
    )


class GraphLimits(BaseModel):
    depth: int
    node_limit: int
    edge_limit: int
    direction: Literal["incoming", "outgoing", "both"]
    relationship_type_ids: list[int]


class GraphTruncation(BaseModel):
    truncated: bool
    reasons: list[Literal["node_limit", "edge_limit"]]
    next_cursor: str | None = Field(
        description="Opaque cursor for the next page, or null when complete."
    )


class TermGraphResponse(BaseModel):
    mode: Literal["term_neighborhood"] = "term_neighborhood"
    root_id: int
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    limits: GraphLimits
    truncation: GraphTruncation


class GlossaryGraphResponse(BaseModel):
    mode: Literal["glossary_model"] = "glossary_model"
    glossary_id: int
    root_id: None = None
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    total_nodes: int
    total_edges: int
    page_size: int
    truncation: GraphTruncation
