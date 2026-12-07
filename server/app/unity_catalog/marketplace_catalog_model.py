"""Persistent Marketplace deployment catalog assignments."""

from typing import Literal

from sqlalchemy import JSON, CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import SensitiveString

SharingKind = Literal["within_domain", "cross_domain"]


class MarketplaceCatalogAssignment(Base):
    """One selectable destination per sharing kind in the current product model."""

    __tablename__ = "marketplace_catalog_assignment"
    __table_args__ = (
        UniqueConstraint(
            "source_system_id",
            "domain_id",
            "sharing_kind",
            name="uq_marketplace_catalog_destination",
        ),
        CheckConstraint(
            "sharing_kind IN ('within_domain', 'cross_domain')",
            name="ck_marketplace_catalog_sharing_kind",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source_system_id: Mapped[int] = mapped_column(
        ForeignKey("source_system.id", ondelete="CASCADE")
    )
    domain_id: Mapped[int] = mapped_column(
        ForeignKey("domain.id", ondelete="CASCADE"), index=True
    )
    sharing_kind: Mapped[SharingKind] = mapped_column(SensitiveString(20))
    catalog_name: Mapped[str] = mapped_column(SensitiveString(255))
    # A registration pointed at another metastore must be explicitly configured again.
    connection_identity: Mapped[list[str]] = mapped_column(JSON)
