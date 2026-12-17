"""MCP write confirmation and receipts for the shared integration lineage policy."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.external_applications.lineage_write_schemas import ApplicationLineageWrite


class LineageUpdateInput(ApplicationLineageWrite):
    """Reuse the API endpoint selectors and require explicit intent to maintain the edge."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "source": {"asset_id": 123},
                    "target": {
                        "qualified_name": "finance.reporting.accounts",
                        "source_system_id": 7,
                    },
                    "description": "Account reporting dependency",
                    "confirmed": True,
                }
            ]
        }
    )
    confirmed: Literal[True]


class LineageDeleteInput(BaseModel):
    """Retract a previously reviewed edge by receipt ID, not by Asset identity."""

    model_config = ConfigDict(extra="forbid")
    edge_id: int = Field(gt=0, strict=True)
    confirmed: Literal[True]


class LineageDeletionReceipt(BaseModel):
    """Acknowledge successful retraction without returning Asset or provider contents."""

    edge_id: int
    deleted: Literal[True] = True
