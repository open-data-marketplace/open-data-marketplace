"""Manage Use Case benefits under the parent Data Domain's existing authority."""

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
    require_resource_contribution,
)
from app.business_values.model import BusinessValue
from app.business_values.schemas import BusinessValueCreate, BusinessValuePatch
from app.core.database.row_version import check_row_version
from app.use_cases.service import read_use_case, require_use_case_editor
from app.users.model import User


def list_values(use_case_id: int, db: Session, actor: User) -> list[BusinessValue]:
    # Benefit visibility follows the authenticated parent's catalogue visibility.
    read_use_case(use_case_id, db, actor)
    return list(
        db.scalars(
            select(BusinessValue)
            .where(BusinessValue.use_case_id == use_case_id)
            .order_by(BusinessValue.id)
        )
    )


def read_value(
    identifier: int, db: Session, actor: User, *, lock: bool = False
) -> BusinessValue:
    # Lock before checking the version so concurrent edits cannot overwrite each other.
    statement = select(BusinessValue).where(BusinessValue.id == identifier)
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    value = db.scalar(statement)
    if value is None:
        raise HTTPException(status_code=404, detail="Business value not found")
    read_use_case(value.use_case_id, db, actor)
    return value


def commit(db: Session) -> None:
    # Benefit changes and their audit receipts share one transaction.
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Business value could not be saved"
        ) from None


def create_value(
    use_case_id: int, data: BusinessValueCreate, db: Session, actor: User
) -> BusinessValue:
    # The URL supplies the immutable parent; unknown Use Cases return the usual 404.
    parent = read_use_case(use_case_id, db, actor)
    require_use_case_editor(actor, parent.domain_id, db)
    set_audit_actor(db, actor)
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.CREATE,
        scopes=[ContributionScope(CS.BUSINESS_VALUE, parent.domain_id)],
    )
    value = BusinessValue(use_case_id=parent.id, **data.model_dump())
    db.add(value)
    commit(db)
    db.refresh(value)
    return value


def update_value(
    identifier: int,
    data: BusinessValuePatch,
    expected_version: int | None,
    db: Session,
    actor: User,
) -> BusinessValue:
    # Apply partial edits only after validating the complete resulting benefit.
    value = read_value(identifier, db, actor, lock=True)
    parent = read_use_case(value.use_case_id, db, actor)
    require_use_case_editor(actor, parent.domain_id, db)
    require_resource_contribution(db, actor, value)
    check_row_version(value.row_version, expected_version, "business value")
    merged = {
        field: getattr(value, field) for field in BusinessValueCreate.model_fields
    }
    merged.update(data.model_dump(exclude_unset=True))
    try:
        validated = BusinessValueCreate.model_validate(merged)
    except ValidationError:
        raise HTTPException(
            status_code=422,
            detail="Business value measurement or recurrence is invalid",
        ) from None
    set_audit_actor(db, actor)
    for field, content in validated.model_dump().items():
        setattr(value, field, content)
    value.row_version += 1
    commit(db)
    db.refresh(value)
    return value


def delete_value(
    identifier: int, expected_version: int | None, db: Session, actor: User
) -> None:
    # Deleting a benefit requires the same domain authority and version as editing it.
    value = read_value(identifier, db, actor, lock=True)
    parent = read_use_case(value.use_case_id, db, actor)
    require_use_case_editor(actor, parent.domain_id, db)
    require_resource_contribution(db, actor, value, CA.DELETE)
    check_row_version(value.row_version, expected_version, "business value")
    set_audit_actor(db, actor)
    db.delete(value)
    commit(db)
