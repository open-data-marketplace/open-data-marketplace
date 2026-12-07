from typing import TYPE_CHECKING, Literal

from sqlalchemy import Enum, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.domains.model import Domain
    from app.users.model import User

DomainResponsibilityRole = Literal["steward", "lead_data_steward", "data_domain_owner"]
ROLE_LABELS: dict[DomainResponsibilityRole, str] = {
    "steward": "Steward",
    "lead_data_steward": "Lead Data Steward",
    "data_domain_owner": "Data Domain Owner",
}
ROLE_DESCRIPTIONS: dict[DomainResponsibilityRole, str] = {
    "steward": "Responsible for data stewardship within the domain.",
    "lead_data_steward": "Coordinates data stewardship activities across the domain.",
    "data_domain_owner": "Accountable for governance, quality and value in the domain.",
}


class UserDomainResponsibility(Base):
    __tablename__ = "user_domain_responsibility"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "domain_id",
            "role",
            name="uq_user_domain_responsibility",
        ),
        Index("ix_user_domain_responsibility_domain_role", "domain_id", "role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey(
            "users.id", name="fk_user_domain_responsibility_user", ondelete="CASCADE"
        ),
        nullable=False,
        index=True,
    )
    domain_id: Mapped[int] = mapped_column(
        ForeignKey(
            "domain.id",
            name="fk_user_domain_responsibility_domain",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )
    domain: Mapped["Domain"] = relationship(lazy="joined")
    role: Mapped[DomainResponsibilityRole] = mapped_column(
        Enum(
            "steward",
            "lead_data_steward",
            "data_domain_owner",
            name="user_domain_responsibility_role",
            validate_strings=True,
        ),
        nullable=False,
    )
    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id",
            name="fk_user_domain_responsibility_created_by",
            ondelete="SET NULL",
        ),
        nullable=True,
        index=True,
    )
    user: Mapped["User"] = relationship(
        back_populates="domain_responsibilities",
        foreign_keys=[user_id],
    )

    @property
    def role_label(self) -> str:
        return ROLE_LABELS[self.role]

    @property
    def description(self) -> str:
        return ROLE_DESCRIPTIONS[self.role]
