"""One checked strategic assessment operation and shared discovery predicates."""

from collections.abc import Sequence
from datetime import UTC, datetime

from fastapi import HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.orm import Session

from app.authorization.principal import Principal
from app.use_cases.model import StrategicDriver, UseCase, UseCaseStrategicDriver
from app.use_cases.strategic_definitions import STRATEGIC_FIELDS
from app.use_cases.strategic_schemas import StrategicDriverResponse, StrategicFields
from app.users.model import User


def list_strategic_drivers(db: Session) -> list[StrategicDriverResponse]:
    # The controlled reference table is the source of driver names and stable codes.
    return [
        StrategicDriverResponse.model_validate(row)
        for row in db.scalars(select(StrategicDriver).order_by(StrategicDriver.id))
    ]


def apply_strategy(
    db: Session, use_case: UseCase, data: BaseModel, actor: Principal
) -> bool:
    # Full writes from older clients preserve strategic metadata they did not send.
    supplied = data.model_dump(include=set(STRATEGIC_FIELDS), exclude_unset=True)
    if not supplied:
        return False
    previous = {
        "strategic_importance": use_case.strategic_importance,
        "strategic_drivers": use_case.strategic_driver_codes,
        "strategic_justification": use_case.strategic_justification,
    }
    try:
        values = StrategicFields.model_validate(previous | supplied)
    except ValidationError:
        raise HTTPException(
            422,
            "High and Critical strategic importance require a non-blank strategic justification; select registered, unique strategic drivers",
        ) from None
    # Comparing driver sets prevents reordering or unchanged form submissions from creating fake reassessments.
    changed = (
        values.strategic_importance != previous["strategic_importance"]
        or values.strategic_justification != previous["strategic_justification"]
        or set(values.strategic_drivers) != set(use_case.strategic_driver_codes)
    )
    if not changed:
        return False
    if not isinstance(actor, User) or actor.is_disabled:
        raise HTTPException(
            403, "Strategic assessments require an authenticated human Use Case editor"
        )
    drivers = (
        list(
            db.scalars(
                select(StrategicDriver).where(
                    StrategicDriver.code.in_(values.strategic_drivers)
                )
            )
        )
        if values.strategic_drivers
        else []
    )
    if {driver.code for driver in drivers} != set(values.strategic_drivers):
        raise HTTPException(422, "Select only registered strategic drivers")
    # All validation precedes mutation; association changes participate in the caller's transaction and audit.
    retained = []
    desired = {driver.id for driver in drivers}
    for link in use_case.strategy_links:
        if link.strategic_driver_id in desired:
            retained.append(link)
        else:
            db.delete(link)
    existing = {link.strategic_driver_id for link in retained}
    use_case.strategy_links = retained + [
        UseCaseStrategicDriver(strategic_driver_id=driver.id, driver=driver)
        for driver in drivers
        if driver.id not in existing
    ]
    use_case.strategic_importance = values.strategic_importance
    use_case.strategic_justification = values.strategic_justification
    use_case.strategic_assessed_at = datetime.now(UTC).replace(tzinfo=None)
    use_case.strategic_assessed_by_user_id = actor.id
    use_case.strategic_assessed_by = actor
    return True


def strategy_filters(
    importances: Sequence[str] | None = None, drivers: Sequence[str] | None = None
) -> list[ColumnElement[bool]]:
    # OR applies within a dimension; AND combines dimensions without multiplying Use Case rows.
    conditions: list[ColumnElement[bool]] = []
    if importances:
        importance = UseCase.strategic_importance.in_(
            [value for value in importances if value != "unclassified"]
        )
        conditions.append(
            or_(importance, UseCase.strategic_importance.is_(None))
            if "unclassified" in importances
            else importance
        )
    if drivers:
        conditions.append(
            select(UseCaseStrategicDriver.id)
            .join(StrategicDriver)
            .where(
                UseCaseStrategicDriver.use_case_id == UseCase.id,
                StrategicDriver.code.in_(drivers),
            )
            .exists()
        )
    return conditions


def strategy_search(term: str) -> ColumnElement[bool]:
    # Find narrative justification and controlled motivation labels without treating them as financial value.
    return or_(
        UseCase.strategic_justification.contains(term, autoescape=True),
        select(UseCaseStrategicDriver.id)
        .join(StrategicDriver)
        .where(
            UseCaseStrategicDriver.use_case_id == UseCase.id,
            or_(
                StrategicDriver.code.contains(term, autoescape=True),
                StrategicDriver.name.contains(term, autoescape=True),
            ),
        )
        .exists(),
    )
