"""Application-domain accountability is separate from data-domain stewardship."""

from typing import TYPE_CHECKING, Literal

from sqlalchemy import Enum, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.application_domains.model import ApplicationDomain
from app.core.database.base import Base

if TYPE_CHECKING:
    from app.users.model import User

AssetMetadataRole = Literal["data_custodian", "data_engineer"]
ApplicationDomainRole = Literal[
    "application_domain_owner", "data_custodian", "data_engineer"
]
# Asset custody grants are shared by the scope resolver and the permissions reference.
ASSET_METADATA_ROLES: tuple[AssetMetadataRole, ...] = (
    "data_custodian",
    "data_engineer",
)
TechnicalResponsibilityRole = Literal[ApplicationDomainRole, "application_owner"]
APPLICATION_OWNER_LABEL = "Application Owner"
ROLE_LABELS: dict[ApplicationDomainRole, str] = {
    "application_domain_owner": "Application Domain Owner",
    "data_custodian": "Data Custodian",
    "data_engineer": "Data Engineer",
}
ROLE_DESCRIPTIONS: dict[ApplicationDomainRole, str] = {
    "application_domain_owner": "Accountable for the application domain and its technical responsibility assignments.",
    "data_engineer": "Maintains Asset metadata in the assigned Application Domain and descendants; does not grant underlying data access.",
    "data_custodian": "Responsible for safe storage, security, backup, transport and maintenance of data infrastructure.",
}


class UserApplicationDomainResponsibility(Base):
    # A person may hold each responsibility once per application domain, across many domains.
    __tablename__ = "user_application_domain_responsibility"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "application_domain_id",
            "role",
            name="uq_user_app_domain_responsibility",
        ),
        Index("ix_user_app_domain_resp_domain_role", "application_domain_id", "role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="fk_user_app_domain_resp_user", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    application_domain_id: Mapped[int] = mapped_column(
        ForeignKey(
            "application_domain.id",
            name="fk_user_app_domain_resp_domain",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )
    role: Mapped[ApplicationDomainRole] = mapped_column(
        Enum(
            "application_domain_owner",
            "data_custodian",
            "data_engineer",
            name="application_domain_responsibility_role",
            validate_strings=True,
        ),
        nullable=False,
    )
    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id", name="fk_user_app_domain_resp_creator", ondelete="SET NULL"
        ),
        nullable=True,
        index=True,
    )
    application_domain: Mapped[ApplicationDomain] = relationship(lazy="joined")
    user: Mapped["User"] = relationship(
        back_populates="application_domain_responsibilities",
        foreign_keys=[user_id],
    )

    @property
    def role_label(self) -> str:
        # Use the same business role names on domain contacts and user profiles.
        return ROLE_LABELS[self.role]

    @property
    def description(self) -> str:
        # Explain the responsibility independently of a person's platform access level.
        return ROLE_DESCRIPTIONS[self.role]
