from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MarketplaceActivityEventType = Literal["view", "open", "favorite", "search_click"]
MarketplaceFeedEventType = Literal[MarketplaceActivityEventType, "update", "delete"]
MarketplaceActivityEntityType = Literal[
    "data_product", "business_term", "domain", "glossary", "use_case"
]


class MarketplaceActivityWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(gt=0)
    entity_type: MarketplaceActivityEntityType
    entity_id: int = Field(gt=0)
    event_type: Literal["view"] = "view"


class MarketplaceActivityResponse(MarketplaceActivityWrite):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    event_type: MarketplaceActivityEventType = Field()
    timestamp: datetime


class MarketplaceRecentActivityResponse(MarketplaceActivityResponse):
    entity_name: str | None
    glossary_id: int | None


class MarketplaceActivitySummary(BaseModel):
    views: int
    opens: int
    favorites: int
    search_clicks: int


class MarketplaceActivityFeedItem(BaseModel):
    """A personal interaction or a minimal catalogue change receipt."""

    id: int
    user_id: int
    entity_type: MarketplaceActivityEntityType
    entity_id: int
    event_type: MarketplaceFeedEventType
    timestamp: datetime
    entity_name: str | None
    glossary_id: int | None


class MarketplaceActivityFeedResponse(BaseModel):
    items: list[MarketplaceActivityFeedItem]
    total: int
    summary: MarketplaceActivitySummary
