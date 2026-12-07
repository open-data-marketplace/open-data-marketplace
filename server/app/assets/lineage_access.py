"""Retain legacy scope records while enforcing canonical Source System custody."""

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.assets.access import writable_source_ids as asset_writable_source_ids
from app.core.database.base import Base
from app.users.model import User


class LineageSourceScope(Base):
    # Keep compatibility records without treating them as independent custody grants.
    __tablename__ = "lineage_source_scope"
    source_system_id: Mapped[int] = mapped_column(
        ForeignKey("source_system.id", ondelete="CASCADE"), primary_key=True
    )
    application_domain_id: Mapped[int | None] = mapped_column(
        ForeignKey("application_domain.id", ondelete="RESTRICT"), index=True
    )


def writable_source_ids(db: Session, user: User) -> set[int] | None:
    # Lineage and ordinary Asset writes must never disagree about canonical source custody.
    return asset_writable_source_ids(db, user)
