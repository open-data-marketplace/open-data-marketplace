"""Request and response contracts for manually maintained physical metadata."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ManualKind = Literal["table", "view", "column"]
GlobalName = Annotated[str, StringConstraints(min_length=1, max_length=802)]


class ManualColumnMetadata(BaseModel):
    # These fields use the same names as scanned column metadata.
    model_config = ConfigDict(extra="forbid")

    description: str | None = None
    data_type: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
        ]
        | None
    ) = None
    nullable: bool | None = Field(default=None, strict=True)
    ordinal_position: int | None = Field(default=None, strict=True, gt=0, le=2147483647)


class ManualAssetCreate(ManualColumnMetadata):
    # The global name supplies the physical name and its optional schema qualifier.
    global_asset_name: GlobalName
    asset_type: ManualKind
    parent_global_asset_name: GlobalName | None = None


class ManualAssetTarget(BaseModel):
    # The version is opaque to clients and must match the last read.
    model_config = ConfigDict(extra="forbid")

    global_asset_name: GlobalName
    version: str = Field(min_length=1, max_length=64)


class ManualAssetUpdate(ManualColumnMetadata, ManualAssetTarget):
    """Apply only the supplied metadata fields."""


class ManualAssetRelocate(ManualAssetTarget):
    # Columns supply the intended parent even when only their own name changes.
    new_global_asset_name: GlobalName
    parent_global_asset_name: GlobalName | None = None


class ManualAssetRead(ManualColumnMetadata):
    # Stable Marketplace IDs preserve governance links when a locator changes.
    id: int
    global_asset_name: GlobalName
    parent_global_asset_name: GlobalName | None
    asset_type: ManualKind
    status: Literal["active", "deprecated", "archived", "missing"]
    version: str


class ManualAssetPage(BaseModel):
    # Bounded pages use an Asset ID cursor that is unaffected by renames.
    items: list[ManualAssetRead]
    next_after_id: int | None


class ManualSourceGrant(BaseModel):
    # Each registration grants maintenance independently for a specific source.
    model_config = ConfigDict(extra="forbid")

    enabled: bool


MANUAL_EDITOR_LIMIT = 5000


class ManualAssetEditorRow(ManualAssetRead):
    # The display name can contain literal separators that are escaped in the locator.
    name: str


class ManualAssetEditorSave(BaseModel):
    # One bounded save contains only rows with pending changes.
    model_config = ConfigDict(extra="forbid")

    edits: list[ManualAssetUpdate] = Field(min_length=1, max_length=MANUAL_EDITOR_LIMIT)
