"""The two-column Asset definition workbook and its reviewed changes."""

from typing import Literal

from pydantic import BaseModel


class AssetDefinitionIssue(BaseModel):
    # Excel row numbers help stewards correct the original workbook directly.
    row: int | None = None
    message: str


class AssetDefinitionRow(BaseModel):
    # A preview makes replacement wording visible before any catalogue write.
    row: int
    global_asset_name: str
    current_description: str | None
    description: str | None
    action: Literal["changed", "unchanged", "blank"]


class AssetDefinitionPreview(BaseModel):
    # Only an entirely valid review receives a short-lived confirmation token.
    rows: list[AssetDefinitionRow]
    issues: list[AssetDefinitionIssue]
    changed: int
    unchanged: int
    blank: int
    token: str | None


class AssetDefinitionResult(BaseModel):
    # The response is returned only after every reviewed update commits together.
    updated: int
