from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base
from app.core.database.types import String, Text

if TYPE_CHECKING:
    from app.business_rules.model import BusinessRule


class Domain(Base):
    __tablename__ = "domain"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    functional_owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="fk_domain_functional_owner", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    icon: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parent_domain_id: Mapped[int | None] = mapped_column(
        ForeignKey("domain.id", name="fk_domain_parent", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    # Historical Rule ownership prevents a Domain deletion from orphaning governance records.
    business_rules: Mapped[list["BusinessRule"]] = relationship(
        back_populates="data_domain",
        passive_deletes="all",
        lazy="raise",
    )
