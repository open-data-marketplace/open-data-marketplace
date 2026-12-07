"""Excel review and import receipts for a Manual Source system."""

from typing import Literal

from pydantic import BaseModel

from app.assets.definition_schemas import AssetDefinitionIssue


class ManualWorkbookChange(BaseModel):
    # Typed cell values preserve FALSE and distinguish unknown values from zero.
    field: str
    before: str | bool | int | None
    after: str | bool | int | None


class ManualWorkbookRow(BaseModel):
    # Users can match a proposed action to the original row in Excel.
    row: int
    global_asset_name: str
    asset_type: str
    action: Literal["create", "update", "unchanged"]
    changes: list[ManualWorkbookChange]


class ManualWorkbookResult(BaseModel):
    # Counts describe one atomic workbook transaction.
    created: int = 0
    updated: int = 0
    unchanged: int = 0


class ManualWorkbookPreview(ManualWorkbookResult):
    # Only a valid review receives an actor- and file-bound confirmation token.
    rows: list[ManualWorkbookRow]
    issues: list[AssetDefinitionIssue]
    token: str | None = None
