"""Persist application domains independently of the data domain catalogue."""

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import String, Text


class ApplicationDomain(Base):
    # Every application domain has its own accountable person and optional parent.
    __tablename__ = "application_domain"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    application_domain_owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="fk_application_domain_owner", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    parent_application_domain_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "application_domain.id",
            name="fk_application_domain_parent",
            ondelete="RESTRICT",
        ),
        nullable=True,
        index=True,
    )
