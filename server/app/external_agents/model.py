"""Shared credentials and typed identities issued by administrators for external clients."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.authorization.principal import AgentRole
from app.core.database.base import Base
from app.core.database.types import JSON, String, Text


class ExternalAgentToken(Base):
    # Only a digest is retained; the bearer credential is disclosed once at creation.
    __tablename__ = "external_agent_token"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    agent_id: Mapped[int | None] = mapped_column(
        ForeignKey("external_agent.id", ondelete="RESTRICT"), index=True
    )
    agent: Mapped["ExternalAgent | None"] = relationship(lazy="joined")
    application: Mapped["ExternalApplication | None"] = relationship(
        lazy="joined", viewonly=True
    )
    client: Mapped["ExternalClient | None"] = relationship(lazy="joined", viewonly=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    token_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    created_by_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    @property
    def domain_id(self) -> int | None:
        # Legacy credentials remain unconfigured until an administrator assigns a domain.
        return (
            self.client.domain_id
            if self.client
            else self.agent.domain_id
            if self.agent
            else None
        )

    @property
    def domain_role(self) -> str:
        # A missing agent grants no governance capabilities.
        return self.agent.domain_role if self.agent else "reader"

    @property
    def enabled(self) -> bool:
        # Deactivating the stable client immediately disables every issued credential.
        client = self.client or self.agent
        return bool(
            client
            and client.enabled
            and client.domain_id is not None
            and client.deleted_at is None
        )

    @property
    def permissions(self) -> list[str]:
        # Tool grants belong to the identity, never to its issuer or an individual secret.
        return self.agent.permissions if self.agent else []


class ExternalClient(Base):
    # Client authority survives token rotation and is separate from the issuing administrator.
    __tablename__ = "external_agent"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    client_type: Mapped[str] = mapped_column(
        Enum("external_agent", "external_application", name="external_client_kind"),
        nullable=False,
        default="external_agent",
        server_default="external_agent",
        index=True,
    )
    __mapper_args__ = {"polymorphic_on": client_type}
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
    tokens: Mapped[list["ExternalAgentToken"]] = relationship(
        lazy="select", viewonly=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    domain_id: Mapped[int | None] = mapped_column(
        ForeignKey("domain.id", ondelete="SET NULL"), index=True
    )
    domain_role: Mapped[AgentRole] = mapped_column(
        String(32), nullable=False, default="reader"
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    permissions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class ExternalAgent(ExternalClient):
    # Existing references and agent-only queries never acquire application identities.
    __mapper_args__ = {"polymorphic_identity": "external_agent"}


class ExternalApplication(ExternalClient):
    # The stable application shares credential infrastructure without inheriting agent authority.
    __mapper_args__ = {"polymorphic_identity": "external_application"}

    @property
    def scan_permissions(self) -> list[str]:
        # Administration exposes only scanning grants, leaving publication capability unchanged.
        return [
            permission
            for permission in self.permissions
            if permission.startswith(("catalog_scan_", "data_quality_"))
        ]

    @property
    def api_permissions(self) -> list[str]:
        # Expose reviewed application capabilities without exposing internal agent grants.
        from app.external_applications.permission_catalogue import AVAILABLE_PERMISSIONS

        return sorted(set(self.permissions) & AVAILABLE_PERMISSIONS.keys())


class AgentInvocation(Base):
    # Shared MCP receipts retain the established model import for existing administrator audit callers.
    __tablename__ = "mcp_invocation"
    __table_args__ = (Index("ix_mcp_invocation_created_at", "created_at"),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    # Receipt identities are historical snapshots; live-record deletion must never erase or reject them.
    agent_id: Mapped[int | None] = mapped_column(index=True, nullable=True)
    credential_id: Mapped[int | None] = mapped_column(nullable=True)
    caller_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="agent"
    )
    agent_name: Mapped[str | None] = mapped_column(String(255))
    username: Mapped[str | None] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(255))
    domain_id: Mapped[int | None] = mapped_column(nullable=True)
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    action: Mapped[str | None] = mapped_column(String(40))
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    status_code: Mapped[int] = mapped_column(nullable=False)
    duration_ms: Mapped[int] = mapped_column(nullable=False)
