"""Administrator contracts for moving whole physical Asset hierarchies."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

MoveKind = Literal["catalog", "schema", "database"]


class AssetMoveItem(BaseModel):
    # Display source and parent context without treating names as Asset identities.
    id: int
    name: str
    source_system_id: int | None
    source_system_name: str
    catalog: str | None
    kind: MoveKind
    child_count: int


class AssetMovePage(BaseModel):
    # Filtering and paging happen before loading display rows.
    items: list[AssetMoveItem]
    total: int


class AssetMoveSelection(BaseModel):
    # Bound the explicit selection, independently of the size of its descendant population.
    asset_ids: Annotated[
        list[Annotated[int, Field(gt=0)]], Field(min_length=1, max_length=100)
    ]


class AssetMovePreview(BaseModel):
    # The receipt binds confirmation to the exact reviewed hierarchy and Asset versions.
    items: list[AssetMoveItem]
    asset_count: int
    child_count: int
    token: str


class AssetMoveValidationRequest(AssetMoveSelection):
    destination_source_system_id: Annotated[int, Field(gt=0)]
    token: Annotated[str, Field(min_length=64, max_length=64)]


class AssetMoveConflict(BaseModel):
    # Container names explain why the selected hierarchy cannot enter the destination.
    kind: MoveKind
    name: str
    message: str


class AssetMoveValidation(BaseModel):
    # Only a successful check supplies destination-bound proof for the subsequent move.
    valid: bool
    conflicts: list[AssetMoveConflict]
    validation_token: str | None = None


class AssetMoveRequest(AssetMoveValidationRequest):
    # Direct API callers must complete the same Validate step as the dialog.
    validation_token: Annotated[str, Field(min_length=64, max_length=64)]


class AssetMoveResult(BaseModel):
    # Counts refer to unique Asset identities, including the selected parent records.
    moved_count: int
