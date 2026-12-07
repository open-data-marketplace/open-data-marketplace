"""Explicit Business Term to physical Asset meaning, independent of Products."""

from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base


class BusinessTermAssetMapping(Base):
    """One reviewed assertion that an Asset implements a Business Term."""

    __tablename__ = "business_term_asset_mapping"
    __table_args__ = (
        UniqueConstraint(
            "business_term_id", "asset_id", name="uq_term_asset_mapping_pair"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    business_term_id: Mapped[int] = mapped_column(
        ForeignKey(
            "business_term.id", name="fk_term_asset_mapping_term", ondelete="CASCADE"
        ),
        nullable=False,
        index=True,
    )
    asset_id: Mapped[int] = mapped_column(
        ForeignKey("asset.id", name="fk_term_asset_mapping_asset", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
