"""Manage the work performed within a Use Case."""

from typing import Annotated

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.authorization.contributions import require_resource_contribution
from app.discovery.catalogue import PublicCatalogue
from app.use_cases.model import (
    ACTIVITY_NAME_UNIQUE_INDEX,
    UseCase,
    UseCaseActivity,
    UseCaseActivityType,
)
from app.use_cases.service import read_use_case, require_use_case_editor
from app.users.model import User


class UseCaseActivityCreate(BaseModel):
    # The parent and effective Owner are resolved by the server.
    model_config = ConfigDict(extra="forbid")

    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
    ]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    activity_type: UseCaseActivityType | None = None
    owner_override_id: Annotated[int, Field(gt=0)] | None = None


class UseCaseActivityOwner(BaseModel):
    # The list needs only the identity and name used by the Marketplace person link.
    model_config = ConfigDict(from_attributes=True)

    id: int
    firstname: str
    lastname: str
    username: str


class UseCaseActivityResponse(BaseModel):
    # Report whether the displayed Owner is inherited so the list can label it.
    id: int
    name: str
    description: str
    activity_type: UseCaseActivityType | None
    owner: UseCaseActivityOwner
    inherits_owner: bool


def activity_response(
    activity: UseCaseActivity, owner: User
) -> UseCaseActivityResponse:
    # Return the same effective ownership representation on reads and creates.
    return UseCaseActivityResponse(
        id=activity.id,
        name=activity.name,
        description=activity.description,
        activity_type=activity.activity_type,
        owner=UseCaseActivityOwner.model_validate(owner),
        inherits_owner=activity.owner_override_id is None,
    )


def list_activities(
    use_case_id: int, db: Session, actor: User | None
) -> list[UseCaseActivityResponse]:
    # Resolve every effective Owner in the same query, including recent Use Case handovers.
    if actor is None:
        PublicCatalogue(db).require("use_case", use_case_id)
    else:
        read_use_case(use_case_id, db, actor)
    rows = db.execute(
        select(UseCaseActivity, User)
        .join(UseCase, UseCaseActivity.use_case_id == UseCase.id)
        .join(
            User,
            User.id
            == func.coalesce(
                UseCaseActivity.owner_override_id, UseCase.use_case_owner_id
            ),
        )
        .where(UseCaseActivity.use_case_id == use_case_id)
        .order_by(UseCaseActivity.id)
    )
    return [activity_response(activity, owner) for activity, owner in rows]


def editable_parent(use_case_id: int, db: Session, actor: User) -> UseCase:
    # Activity changes are edits to the parent Use Case and share its contribution policy.
    parent = read_use_case(use_case_id, db, actor)
    require_use_case_editor(actor, parent.domain_id, db)
    require_resource_contribution(db, actor, parent)
    set_audit_actor(db, actor)
    return parent


def locked_activity(parent: UseCase, activity_id: int, db: Session) -> UseCaseActivity:
    # Scope mutations to the displayed Use Case and serialize writes to the same Activity.
    activity = db.scalar(
        select(UseCaseActivity)
        .where(
            UseCaseActivity.use_case_id == parent.id, UseCaseActivity.id == activity_id
        )
        .with_for_update()
    )
    if activity is None:
        raise HTTPException(status_code=404, detail="Activity not found.")
    return activity


def save_activity(
    parent: UseCase, activity: UseCaseActivity, data: UseCaseActivityCreate, db: Session
) -> UseCaseActivityResponse:
    # Existing assignments may be retained after an account is disabled, while new ones must be enabled.
    owner = db.get(User, data.owner_override_id or parent.use_case_owner_id)
    if owner is None or (
        data.owner_override_id is not None
        and data.owner_override_id != activity.owner_override_id
        and owner.is_disabled
    ):
        raise HTTPException(status_code=422, detail="Select an enabled Activity Owner.")

    activity.name = data.name
    activity.description = data.description
    activity.activity_type = data.activity_type
    activity.owner_override_id = data.owner_override_id
    db.add(activity)
    try:
        # The Activity and its audit receipt commit as one change.
        db.flush()
        response = activity_response(activity, owner)
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if (
            getattr(getattr(error.orig, "diag", None), "constraint_name", None)
            == ACTIVITY_NAME_UNIQUE_INDEX
        ):
            raise HTTPException(
                status_code=409,
                detail="An Activity with this name already exists in this Use Case.",
            ) from None
        raise HTTPException(
            status_code=409, detail="The Activity could not be saved."
        ) from None
    return response


def create_activity(
    use_case_id: int, data: UseCaseActivityCreate, db: Session, actor: User
) -> UseCaseActivityResponse:
    # The request URL supplies the Activity's permanent Use Case.
    parent = editable_parent(use_case_id, db, actor)
    return save_activity(parent, UseCaseActivity(use_case_id=parent.id), data, db)


def update_activity(
    use_case_id: int,
    activity_id: int,
    data: UseCaseActivityCreate,
    db: Session,
    actor: User,
) -> UseCaseActivityResponse:
    # The edit dialog submits the complete record, including a possible return to inherited ownership.
    parent = editable_parent(use_case_id, db, actor)
    return save_activity(parent, locked_activity(parent, activity_id, db), data, db)


def delete_activity(
    use_case_id: int, activity_id: int, db: Session, actor: User
) -> None:
    # Remove only the confirmed Activity and retain the parent and its audit history.
    parent = editable_parent(use_case_id, db, actor)
    try:
        db.delete(locked_activity(parent, activity_id, db))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "This Activity is used by a Data Use Contract."
        ) from None
