"""Exact-domain responsibility checks shared by authorization policies."""

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.authorization.principal import AgentPrincipal, Principal
from app.users.domain_responsibility import (
    DomainResponsibilityRole,
    UserDomainResponsibility,
)

GOVERNANCE_ROLES: tuple[DomainResponsibilityRole, ...] = (
    "steward",
    "lead_data_steward",
    "data_domain_owner",
)
PUBLICATION_ROLES: tuple[DomainResponsibilityRole, ...] = (
    "lead_data_steward",
    "data_domain_owner",
)


def has_domain_responsibility(
    db: Session,
    actor: Principal,
    domain_id: int,
    roles: tuple[DomainResponsibilityRole, ...] = GOVERNANCE_ROLES,
) -> bool:
    if isinstance(actor, AgentPrincipal):
        # Agent assignments are exact-domain capabilities and never user responsibility rows.
        return actor.domain_id == domain_id and actor.domain_role in roles
    return (
        db.scalar(
            select(UserDomainResponsibility.id)
            .where(
                UserDomainResponsibility.user_id == actor.id,
                UserDomainResponsibility.domain_id == domain_id,
                UserDomainResponsibility.role.in_(roles),
            )
            .limit(1)
        )
        is not None
    )


def has_any_governance_responsibility(db: Session, actor: Principal) -> bool:
    if isinstance(actor, AgentPrincipal):
        # Reader grants never confer stewardship authority.
        return actor.domain_role in GOVERNANCE_ROLES
    return (
        db.scalar(
            select(UserDomainResponsibility.id)
            .where(
                UserDomainResponsibility.user_id == actor.id,
                UserDomainResponsibility.role.in_(GOVERNANCE_ROLES),
            )
            .limit(1)
        )
        is not None
    )


def responsibility_in_domain(
    actor: Principal,
    domain_id: ColumnElement[int],
    roles: tuple[DomainResponsibilityRole, ...] = GOVERNANCE_ROLES,
) -> ColumnElement[bool]:
    if isinstance(actor, AgentPrincipal):
        # Query predicates reuse the same role and exact-domain decision as object checks.
        return (domain_id == actor.domain_id) & (actor.domain_role in roles)
    return (
        select(UserDomainResponsibility.id)
        .where(
            UserDomainResponsibility.user_id == actor.id,
            UserDomainResponsibility.domain_id == domain_id,
            UserDomainResponsibility.role.in_(roles),
        )
        .exists()
    )
