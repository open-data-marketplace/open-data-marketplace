"""Application-owned Data Flow writes resolve each endpoint independently."""

from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.assets.lineage_import_schemas import ImportTransformation
from app.external_applications.graph_schemas import ApplicationRelatedAsset


class ApplicationLineageEndpoint(BaseModel):
    # A stable Asset ID or exact Qualified Name is required; both may corroborate identity.
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "anyOf": [
                {
                    "required": ["asset_id"],
                    "properties": {
                        "asset_id": {"type": "integer", "exclusiveMinimum": 0}
                    },
                },
                {
                    "required": ["qualified_name"],
                    "properties": {
                        "qualified_name": {
                            "type": "string",
                            "minLength": 1,
                            "pattern": r"\S",
                        }
                    },
                },
            ]
        },
    )
    asset_id: int | None = Field(default=None, gt=0, strict=True)
    qualified_name: str | None = Field(
        default=None, min_length=1, max_length=700, pattern=r"\S"
    )
    source_system_id: int | None = Field(default=None, gt=0, strict=True)

    @model_validator(mode="after")
    def require_identity(self) -> Self:
        # A Source System narrows an identity; it never identifies an Asset by itself.
        if self.asset_id is None and self.qualified_name is None:
            raise ValueError("Provide asset_id or qualified_name for each endpoint")
        return self


class ApplicationLineageWrite(BaseModel):
    # Applications maintain one directed edge without sending arbitrary relationship metadata.
    model_config = ConfigDict(extra="forbid")
    source: ApplicationLineageEndpoint
    target: ApplicationLineageEndpoint
    description: str = Field(default="", max_length=5000)
    transformation: ImportTransformation | None = None


class ApplicationOwnedLineage(BaseModel):
    # The receipt exposes resolved identities and application ownership, never provider metadata.
    id: int
    application_id: int
    domain_id: int
    source: ApplicationRelatedAsset
    target: ApplicationRelatedAsset
    description: str
    transformation: ImportTransformation | None
    created_at: datetime
    updated_at: datetime
