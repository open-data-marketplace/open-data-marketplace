from datetime import datetime
from typing import Literal

from sqlalchemy import DateTime, Enum, ForeignKey, Index, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base


class MarketplaceActivity(Base):
    __tablename__ = "marketplace_activity"
    __table_args__ = (
        Index("ix_marketplace_activity_entity", "entity_type", "entity_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey(
            "users.id", name="fk_marketplace_activity_user", ondelete="RESTRICT"
        ),
        nullable=False,
        index=True,
    )
    entity_type: Mapped[
        Literal["data_product", "business_term", "domain", "glossary", "use_case"]
    ] = mapped_column(
        Enum(
            "data_product",
            "business_term",
            "domain",
            "glossary",
            "use_case",
            name="marketplace_activity_entity_type",
            validate_strings=True,
        ),
        nullable=False,
    )
    entity_id: Mapped[int] = mapped_column(nullable=False)
    event_type: Mapped[Literal["view", "open", "favorite", "search_click"]] = (
        mapped_column(
            Enum(
                "view",
                "open",
                "favorite",
                "search_click",
                name="marketplace_activity_event_type",
                validate_strings=True,
            ),
            nullable=False,
            default="view",
            server_default="view",
        )
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=text("(clock_timestamp() AT TIME ZONE 'UTC')"),
    )
