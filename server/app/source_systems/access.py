"""Separate administrator configuration from branch-scoped owner descriptions and scans."""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.application_domains.scope import owner_domain_ids
from app.authorization import policy
from app.authorization.principal import Principal
from app.source_systems.model import SourceSystem


def can_create_source_system(db: Session, actor: Principal) -> bool:
    # Creating a source establishes privileged connectivity and is administrator-only.
    return policy.is_admin(actor)


def can_manage_source_system(
    db: Session, actor: Principal, source: SourceSystem
) -> bool:
    # Connection and scan-policy configuration is reserved for platform administrators.
    return policy.is_admin(actor)


def can_operate_source_system(
    db: Session, actor: Principal, source: SourceSystem
) -> bool:
    # Application Domain owners may describe and scan sources in their current owned branches.
    return policy.is_admin(actor) or (
        source.application_domain_id is not None
        and source.application_domain_id in owner_domain_ids(db, actor)
    )


def require_source_management(
    db: Session, actor: Principal, source: SourceSystem
) -> None:
    # Only administrators can configure connections, schedules and discovery policies.
    if not can_manage_source_system(db, actor, source):
        raise HTTPException(403, "Only administrators can configure source systems")


def require_source_operation(
    db: Session, actor: Principal, source: SourceSystem
) -> None:
    # Operational access never grants permission to change source configuration.
    if not can_operate_source_system(db, actor, source):
        raise HTTPException(403, "You cannot operate this source system")


def require_source_creation(db: Session, actor: Principal) -> None:
    # Draft connection testing has no persisted source yet but still requires source-management authority.
    if not can_create_source_system(db, actor):
        raise HTTPException(403, "You cannot manage source systems")


def creation_domain_id(
    db: Session, actor: Principal, requested_id: int | None
) -> int | None:
    # Only administrators establish new sources and select their application context.
    require_source_creation(db, actor)
    return requested_id


def require_destination_domain(
    db: Session, actor: Principal, domain_id: int | None
) -> None:
    # Moving a source changes its operational trust boundary and remains administrator-only.
    require_source_creation(db, actor)
