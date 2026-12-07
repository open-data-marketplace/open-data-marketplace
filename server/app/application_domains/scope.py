"""Resolve live, downward-only ownership and technical custody across Application Domain branches."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import (
    ASSET_METADATA_ROLES,
    UserApplicationDomainResponsibility,
)
from app.authorization.principal import Principal
from app.users.model import User


def custodian_domain_ids(db: Session, actor: Principal) -> set[int]:
    # Keep custody-only consumers separate from the broader Asset metadata responsibility.
    return _responsibility_domain_ids(db, actor, ("data_custodian",))


def asset_metadata_domain_ids(db: Session, actor: Principal) -> set[int]:
    # Engineers and Custodians maintain the same metadata, without source administration rights.
    return _responsibility_domain_ids(db, actor, ASSET_METADATA_ROLES)


def _responsibility_domain_ids(
    db: Session, actor: Principal, roles: tuple[str, ...]
) -> set[int]:
    # Resolve enabled human assignments live so revocation takes effect on the next operation.
    if not isinstance(actor, User) or actor.is_disabled:
        return set()
    domains = set(
        db.scalars(
            select(UserApplicationDomainResponsibility.application_domain_id).where(
                UserApplicationDomainResponsibility.user_id == actor.id,
                UserApplicationDomainResponsibility.role.in_(roles),
            )
        )
    )
    return descendant_domain_ids(db, domains)


def owner_domain_ids(db: Session, actor: Principal) -> set[int]:
    # Canonical ownership, rather than a cached responsibility label, controls Source System management.
    if not isinstance(actor, User) or actor.is_disabled:
        return set()
    roots = set(
        db.scalars(
            select(ApplicationDomain.id).where(
                ApplicationDomain.application_domain_owner_id == actor.id
            )
        )
    )
    return descendant_domain_ids(db, roots)


def descendant_domain_ids(db: Session, domains: set[int]) -> set[int]:
    # Include whole owned or custodied branches without granting access upward or sideways.
    if not domains:
        return domains
    hierarchy = db.execute(
        select(ApplicationDomain.id, ApplicationDomain.parent_application_domain_id)
    ).all()
    while True:
        expanded = domains | {
            identifier for identifier, parent in hierarchy if parent in domains
        }
        if expanded == domains:
            return domains
        domains = expanded
