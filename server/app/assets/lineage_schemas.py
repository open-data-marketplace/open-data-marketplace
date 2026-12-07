"""Graph-oriented response schemas for technical Asset lineage."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from app.assets.model import AssetStatus
from app.assets.schemas import AssetTypeSummary
from app.source_systems.schemas import SourceSystemSummary

LineageLevel = Literal["table", "column"]
LineageTraversalDirection = Literal["upstream", "downstream", "both"]
LineageNodeDirection = Literal["root", "upstream", "downstream", "both"]
LineageProvider = Literal["persisted", "databricks"]


class LineageAssetContext(BaseModel):
    id: int
    name: str
    display_name: str | None


class LineageRootAsset(LineageAssetContext):
    asset_type: AssetTypeSummary
    external_qualified_name: str | None


class LineageNode(LineageAssetContext):
    # REST and MCP both publish the schema context under its existing wire name.
    model_config = ConfigDict(serialize_by_alias=True)

    asset_type: AssetTypeSummary
    status: AssetStatus
    source_system: SourceSystemSummary | None
    external_qualified_name: str | None
    catalog: LineageAssetContext | None
    schema_context: LineageAssetContext | None = Field(serialization_alias="schema")
    table: LineageAssetContext | None
    distance: int
    direction: LineageNodeDirection


class LineageEdge(BaseModel):
    id: int
    source_asset_id: int
    target_asset_id: int
    relationship_type: Literal["data_flow"] = "data_flow"
    metadata: dict[str, JsonValue] | None


class LineageGraphResponse(BaseModel):
    root_asset_id: int
    root_asset_type: str
    root_asset: LineageRootAsset
    level: LineageLevel
    direction: LineageTraversalDirection
    depth: int
    nodes: list[LineageNode]
    edges: list[LineageEdge]
    truncated: bool
    scope_limited: bool = False
    scope_domain_id: int | None = None
