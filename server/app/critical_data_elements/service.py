"""Scoped designation governance using existing catalogue responsibilities and audit."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.assets.model import Asset
from app.audit.service import set_audit_actor
from app.authorization import domain_scope, policy
from app.authorization.contribution_capabilities import (
    availability,
    contributing_domains,
)
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
    require_resource_contribution,
)
from app.business_terms.models.term import BusinessTerm
from app.core.database.row_version import check_row_version
from app.critical_data_elements import repository
from app.critical_data_elements.enums import CDEStatus
from app.critical_data_elements.model import CriticalDataElement as CDE
from app.critical_data_elements.schemas import (
    CatalogueSummary,
    CDECreate,
    CDEFilters,
    CDEOptions,
    CDEPage,
    CDEPatch,
    CDEPermissions,
    CDEResponse,
    CDEStatistics,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.repository import restrict_to_visible
from app.tags.authorization import require_enabled_user
from app.users.model import User


def require_manage(
    db: Session, actor: User, domain_id: int | None, *, decision: bool = False
) -> None:
    # Enterprise authority is global-admin only; domain approval/retirement reuse publication responsibilities.
    require_enabled_user(actor)
    allowed = policy.is_admin(actor) or (
        domain_id is not None
        and policy.has_domain_responsibility(
            db,
            actor,
            domain_id,
            domain_scope.PUBLICATION_ROLES
            if decision
            else domain_scope.GOVERNANCE_ROLES,
        )
    )
    if not allowed:
        raise HTTPException(403, "You cannot perform this CDE governance operation")


def readable_term(db: Session, actor: User, identity: int) -> BusinessTerm:
    # Private terms remain indistinguishable from missing terms, including indirect relationship endpoints.
    require_enabled_user(actor)
    term = db.scalar(
        restrict_to_visible(select(BusinessTerm).join(Glossary), actor).where(
            BusinessTerm.id == identity
        )
    )
    if term is None:
        raise HTTPException(404, "Business Term not found")
    return term


def read(db: Session, actor: User, identity: int, *, lock: bool = False) -> CDE:
    # All service entry points enforce enabled-account and term visibility checks independently of HTTP.
    require_enabled_user(actor)
    row = repository.get(db, actor, identity, lock=lock)
    if row is None:
        raise HTTPException(404, "Critical Data Element not found")
    return row


def list_cdes(
    db: Session, actor: User, filters: CDEFilters, offset: int, limit: int
) -> CDEPage:
    # Eager summaries keep query count constant as page size grows.
    require_enabled_user(actor)
    rows, total = repository.list_designations(db, actor, filters, offset, limit)
    return CDEPage(
        items=[CDEResponse.model_validate(row) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )


def _check_users(db: Session, owner_id: int | None, steward_id: int | None) -> None:
    # Accountability is metadata, not a permission grant; only existing enabled people may be selected.
    for name, identity in (("owner_id", owner_id), ("steward_id", steward_id)):
        if identity is not None:
            user = db.get(User, identity)
            if user is None or user.is_disabled:
                raise HTTPException(422, f"{name} must reference an enabled User")


def _commit(db: Session) -> None:
    # Roll back the whole operation on either a constraint race or optimistic-concurrency conflict.
    try:
        db.commit()
    except StaleDataError:
        db.rollback()
        raise HTTPException(412, "CDE was changed by someone else") from None
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "CDE scope already exists or a referenced record changed"
        ) from None


def create(db: Session, actor: User, data: CDECreate) -> CDE:
    # A cross-domain designation needs authority in its own scope and read access to its referenced term.
    require_manage(db, actor, data.data_domain_id)
    term = readable_term(db, actor, data.business_term_id)
    if term.archived or not term.current:
        raise HTTPException(
            409, "Restore the Business Term before designating it critical"
        )
    if data.data_domain_id is not None and db.get(Domain, data.data_domain_id) is None:
        raise HTTPException(404, "Data Domain not found")
    _check_users(db, data.owner_id, data.steward_id)
    set_audit_actor(db, actor)
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.CREATE,
        scopes=[ContributionScope(CS.CRITICAL_DATA_ELEMENT, data.data_domain_id)],
    )
    row = CDE(**data.model_dump(), created_by=actor.id, status=CDEStatus.PROPOSED)
    try:
        repository.insert(db, row)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "A CDE already exists for this Business Term and scope; reuse it"
        ) from None
    _commit(db)
    return read(db, actor, row.id)


def update(
    db: Session, actor: User, identity: int, data: CDEPatch, expected: int | None
) -> CDE:
    # An edit cannot change scope, lifecycle or approval metadata; retired records must be reactivated first.
    row = read(db, actor, identity, lock=True)
    require_manage(db, actor, row.data_domain_id)
    require_resource_contribution(db, actor, row)
    check_row_version(row.row_version, expected, "CDE")
    if row.status == CDEStatus.RETIRED:
        raise HTTPException(409, "Reactivate the CDE before editing")
    values = data.model_dump(exclude_unset=True)
    _check_users(db, data.owner_id, data.steward_id)
    set_audit_actor(db, actor)
    for name, value in values.items():
        setattr(row, name, value)
    if values:
        # Use the same UTC clock as approval metadata, independent of the MySQL session timezone.
        row.updated_at = datetime.now(UTC).replace(tzinfo=None)
        row.row_version += 1
    _commit(db)
    return read(db, actor, identity)


def transition(
    db: Session,
    actor: User,
    identity: int,
    action: Literal["approve", "retire", "reactivate"],
    expected: int | None,
) -> CDE:
    # Lifecycle operations serialize writers and require the exact reviewed version before any decision.
    row = read(db, actor, identity, lock=True)
    require_manage(
        db, actor, row.data_domain_id, decision=action in {"approve", "retire"}
    )
    require_resource_contribution(
        db,
        actor,
        row,
        {"approve": CA.APPROVE, "retire": CA.RETIRE, "reactivate": CA.RESTORE}[action],
    )
    check_row_version(row.row_version, expected, "CDE")
    allowed = {
        "approve": {CDEStatus.PROPOSED},
        "retire": {CDEStatus.PROPOSED, CDEStatus.APPROVED},
        "reactivate": {CDEStatus.RETIRED},
    }
    if row.status not in allowed[action]:
        raise HTTPException(409, "Invalid CDE lifecycle transition")
    if action == "approve":
        term = readable_term(db, actor, row.business_term_id)
        if term.archived or not term.current:
            raise HTTPException(
                409, "Restore the Business Term before approving its CDE"
            )
    set_audit_actor(db, actor)
    now = datetime.now(UTC).replace(tzinfo=None)
    if action == "approve":
        row.status = CDEStatus.APPROVED
        row.approved_by, row.approved_at = actor.id, now
    elif action == "retire":
        row.status = CDEStatus.RETIRED
        row.retired_by, row.retired_at = actor.id, now
    else:
        row.status = CDEStatus.PROPOSED
        row.approved_by = row.approved_at = row.retired_by = row.retired_at = None
    row.updated_at = now
    row.row_version += 1
    _commit(db)
    return read(db, actor, identity)


def related_physical_assets(
    db: Session, actor: User, identity: int, offset: int = 0, limit: int = 25
) -> list[Asset]:
    # Preserve glossary privacy before following existing, published Data Product associations.
    row = read(db, actor, identity)
    if offset < 0 or not 1 <= limit <= 100:
        raise HTTPException(422, "Invalid pagination")
    return repository.related_assets(db, row.business_term_id, offset, limit)


def permissions(db: Session, actor: User, identity: int) -> CDEPermissions:
    # Evaluate each lifecycle action against its existing scope policy and current status.
    row = read(db, actor, identity)
    manage = policy.is_admin(actor) or (
        row.data_domain_id is not None
        and policy.has_domain_responsibility(
            db, actor, row.data_domain_id, domain_scope.GOVERNANCE_ROLES
        )
    )
    decide = policy.is_admin(actor) or (
        row.data_domain_id is not None
        and policy.has_domain_responsibility(
            db, actor, row.data_domain_id, domain_scope.PUBLICATION_ROLES
        )
    )
    # Availability narrows each action without hiding the designation or its history.
    allowed = availability(
        db, actor, ContributionSubject.CRITICAL_DATA_ELEMENT, row.data_domain_id
    ).allowed
    manage = manage and allowed
    decide = decide and allowed
    return CDEPermissions(
        edit=manage and row.status != CDEStatus.RETIRED,
        # History stays readable, but an archived or unavailable Term cannot receive approval.
        approve=decide
        and row.status == CDEStatus.PROPOSED
        and not row.business_term.archived
        and row.business_term.current,
        retire=decide and row.status != CDEStatus.RETIRED,
        reactivate=manage and row.status == CDEStatus.RETIRED,
    )


def options(db: Session, actor: User) -> CDEOptions:
    # Reuse exact-domain responsibilities for the scope picker, including owner responsibilities.
    require_enabled_user(actor)
    statement = (
        select(Domain)
        .where(
            contributing_domains(
                ContributionSubject.CRITICAL_DATA_ELEMENT, Domain.id.expression
            )
        )
        .order_by(Domain.name)
    )
    if not policy.is_admin(actor):
        statement = statement.where(
            domain_scope.responsibility_in_domain(actor, Domain.id.expression)
        )
    return CDEOptions(
        enterprise=policy.is_admin(actor),
        domains=[
            CatalogueSummary.model_validate(domain) for domain in db.scalars(statement)
        ],
    )


def statistics(db: Session, actor: User) -> CDEStatistics:
    # Aggregate accessible records in SQL; retired designations never contribute to overdue reviews.
    require_enabled_user(actor)
    rows = repository.visible(actor).subquery()
    total, enterprise, due = db.execute(
        select(
            func.count(),
            func.sum(case((rows.c.data_domain_id.is_(None), 1), else_=0)),
            func.sum(
                case(
                    (
                        (rows.c.review_date <= datetime.now(UTC).date())
                        & (rows.c.status != CDEStatus.RETIRED),
                        1,
                    ),
                    else_=0,
                )
            ),
        ).select_from(rows)
    ).one()
    return CDEStatistics(
        total=total,
        enterprise=enterprise or 0,
        domain=total - (enterprise or 0),
        due_for_review=due or 0,
    )
