from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.core.database.base import Base
from app.core.database.types import String
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.roles import PLATFORM_ROLE_VALUES, PlatformRole

if TYPE_CHECKING:
    from app.business_rules.model import BusinessRule


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("username", name="uq_users_username"),
        UniqueConstraint(
            "identity_provider",
            "external_tenant_id",
            "external_subject_id",
            name="uq_users_external_identity",
        ),
    )

    def __init__(self, **kwargs: object) -> None:
        # New accounts can sign in unless an administrator explicitly suspends them.
        kwargs.setdefault("is_disabled", False)
        super().__init__(**kwargs)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(255), nullable=False)
    firstname: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", server_default=""
    )
    lastname: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", server_default=""
    )
    password: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[PlatformRole] = mapped_column(
        Enum(
            *PLATFORM_ROLE_VALUES,
            name="user_role",
            validate_strings=True,
        ),
        nullable=False,
        default="guest",
        server_default="guest",
    )
    # Advancing the generation revokes all previously issued account cookies.
    session_version: Mapped[int] = mapped_column(
        nullable=False, default=0, server_default="0"
    )
    # Suspension preserves content ownership while denying all account access.
    is_disabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    # External identity never links accounts by mutable email or username.
    identity_provider: Mapped[str | None] = mapped_column(String(32))
    external_tenant_id: Mapped[str | None] = mapped_column(String(36))
    external_subject_id: Mapped[str | None] = mapped_column(String(255))
    display_name: Mapped[str | None] = mapped_column(String(255))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime)
    # A missing destination opens Marketplace Home; deleted domains clear the saved choice.
    start_domain_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "domain.id",
            name="fk_users_start_domain",
            ondelete="SET NULL",
            use_alter=True,
        ),
        index=True,
    )
    domain_responsibilities: Mapped[list["UserDomainResponsibility"]] = relationship(
        back_populates="user",
        foreign_keys="UserDomainResponsibility.user_id",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    # Application responsibilities are loaded only when needed, preserving existing catalogue read costs.
    application_domain_responsibilities: Mapped[
        list["UserApplicationDomainResponsibility"]
    ] = relationship(
        back_populates="user",
        foreign_keys="UserApplicationDomainResponsibility.user_id",
        cascade="all, delete-orphan",
        lazy="select",
    )
    # Accountability is retained per Rule version; account suspension does not erase assignments.
    owned_business_rules: Mapped[list["BusinessRule"]] = relationship(
        back_populates="owner",
        foreign_keys="BusinessRule.owner_id",
        passive_deletes="all",
        lazy="raise",
    )
    stewarded_business_rules: Mapped[list["BusinessRule"]] = relationship(
        back_populates="steward",
        foreign_keys="BusinessRule.steward_id",
        passive_deletes="all",
        lazy="raise",
    )
    created_business_rules: Mapped[list["BusinessRule"]] = relationship(
        back_populates="created_by",
        foreign_keys="BusinessRule.created_by_id",
        passive_deletes="all",
        lazy="raise",
    )

    @property
    def roles_and_responsibilities(self) -> list["UserDomainResponsibility"]:
        return self.domain_responsibilities

    @property
    def effective_start_domain_id(self) -> int | None:
        # A previous choice stops applying when its domain responsibility ends.
        return (
            self.start_domain_id
            if any(
                assignment.domain_id == self.start_domain_id
                for assignment in self.domain_responsibilities
            )
            else None
        )
