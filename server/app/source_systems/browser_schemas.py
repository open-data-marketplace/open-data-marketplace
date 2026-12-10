"""Read-only projections of the existing technical Asset catalogue."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, JsonValue

from app.assets.model import AssetStatus
from app.source_systems.schemas import TechnicalAssetCounts

TechnicalAssetCode = Literal[
    "catalog",
    "database",
    "schema",
    "table",
    "view",
    "column",
    "collection",
    "field",
    "volume",
    "directory",
    "file",
]


class SourceContainerRead(BaseModel):
    id: int
    name: str
    asset_type_code: str


class SourceAssetRead(BaseModel):
    id: int
    name: str
    description: str | None
    asset_type_code: str
    status: AssetStatus
    last_seen_at: datetime | None
    database_id: int | None = None
    database_name: str | None = None
    schema_id: int | None = None
    schema_name: str | None = None
    table_id: int | None = None
    table_name: str | None = None
    descendant_counts: TechnicalAssetCounts = Field(
        default_factory=TechnicalAssetCounts
    )
    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    metadata_json: dict[str, JsonValue] | None = None
    row_count_estimated: bool | None = None


class SourceAssetPage(BaseModel):
    items: list[SourceAssetRead]
    total: int


class SourceRelationshipRead(BaseModel):
    id: int
    source_asset_id: int
    source_name: str
    relationship_type_code: str
    relationship_type_name: str
    target_asset_id: int
    target_name: str


class SourceRelationshipPage(BaseModel):
    items: list[SourceRelationshipRead]
    total: int
