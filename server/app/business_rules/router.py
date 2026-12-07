"""Authenticated Business Rule browse and append-only governance commands."""

from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, Response

from app.business_rules import service
from app.business_rules.schemas import (
    BusinessRuleCreate,
    BusinessRuleDetail,
    BusinessRuleFilters,
    BusinessRuleLookupPage,
    BusinessRulePage,
    BusinessRuleVersionCreate,
    BusinessRuleVersionPage,
    CheckBusinessRuleChange,
    CheckBusinessRulePage,
)
from app.core.dependencies import CurrentUser, DatabaseSession
from app.core.http_errors import HttpErrorResponse
from app.users.schemas import UserDomainReference

router = APIRouter(
    tags=["Business Rules"],
    responses={code: {"model": HttpErrorResponse} for code in (403, 404, 409)},
)
Identity = Annotated[int, Path(gt=0, le=2147483647)]


@router.get(
    "/business-rules",
    response_model=BusinessRulePage,
    summary="List Business Rules",
    description="Returns the latest version of each Business Rule available for Marketplace browsing.",
)
def list_business_rules(
    db: DatabaseSession,
    actor: CurrentUser,
    filters: Annotated[BusinessRuleFilters, Query()],
) -> BusinessRulePage:
    return service.list_rules(db, actor, filters)


@router.post(
    "/business-rules",
    response_model=BusinessRuleDetail,
    status_code=201,
    summary="Create Business Rule",
    description="Creates version 1 of a governed Business Rule in a Data Domain.",
)
def create_business_rule(
    data: BusinessRuleCreate, db: DatabaseSession, actor: CurrentUser
) -> BusinessRuleDetail:
    return service.create(db, actor, data)


@router.get(
    "/business-rules/management-domains", response_model=list[UserDomainReference]
)
def list_management_domains(
    db: DatabaseSession, actor: CurrentUser
) -> list[UserDomainReference]:
    # Editor options are current responsibilities, never the broader discovery domain list.
    return service.management_domains(db, actor)


@router.get("/business-rules/lookups/{kind}", response_model=BusinessRuleLookupPage)
def lookup_relationships(
    kind: Literal["entities", "attributes", "checks"],
    db: DatabaseSession,
    actor: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> BusinessRuleLookupPage:
    # Bounded catalogue reads expose only relationships accepted by the rule save contract.
    return service.lookup(db, actor, kind, search, offset, limit)


@router.get("/business-rules/checks/{check_id}", response_model=CheckBusinessRulePage)
def list_check_rules(
    check_id: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> CheckBusinessRulePage:
    # The check modal reads current mappings through the existing authenticated Rule boundary.
    return service.check_rules(db, actor, check_id, offset=offset, limit=limit)


@router.get(
    "/business-rules/checks/{check_id}/choices", response_model=CheckBusinessRulePage
)
def list_check_rule_choices(
    check_id: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    data_domain_id: Annotated[int | None, Query(gt=0)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> CheckBusinessRulePage:
    # Choices include only latest, unlinked Rules in Domains the actor can manage.
    return service.check_rules(
        db,
        actor,
        check_id,
        choices=True,
        search=search,
        domain_id=data_domain_id,
        offset=offset,
        limit=limit,
    )


@router.post("/business-rules/checks/{check_id}", response_model=CheckBusinessRulePage)
def change_check_rule(
    check_id: Identity,
    data: CheckBusinessRuleChange,
    db: DatabaseSession,
    actor: CurrentUser,
) -> CheckBusinessRulePage:
    # Reviewed additions, replacements and removals share atomic versioned evidence updates.
    return service.change_check_rule(db, actor, check_id, data)


@router.get(
    "/business-rules/{business_rule_id}",
    response_model=BusinessRuleDetail,
    summary="Get Business Rule",
    description="Returns one specific immutable Business Rule version and its direct governed relationships.",
)
def read_business_rule(
    business_rule_id: Identity, db: DatabaseSession, actor: CurrentUser
) -> BusinessRuleDetail:
    return service.read(db, actor, business_rule_id)


@router.delete(
    "/business-rules/{business_rule_id}",
    status_code=204,
    summary="Delete draft Business Rule",
    description="Deletes all versions and applicability links of a never-published draft Rule. Published history is preserved.",
)
def delete_business_rule(
    business_rule_id: Identity, db: DatabaseSession, actor: CurrentUser
) -> Response:
    # The reviewed latest version and authority over every historical Domain govern deletion.
    service.delete_rule(db, actor, business_rule_id)
    return Response(status_code=204)


@router.post(
    "/business-rules/{business_rule_id}/versions",
    response_model=BusinessRuleDetail,
    status_code=201,
    summary="Create Business Rule version",
    description=(
        "Creates the next immutable version of the latest snapshot. Omitted fields are copied; "
        "supplied relationship arrays replace the set, including [] to clear it. "
        "Stale sources return 409; edits without a material change return 422."
    ),
)
def create_business_rule_version(
    business_rule_id: Identity,
    data: BusinessRuleVersionCreate,
    db: DatabaseSession,
    actor: CurrentUser,
) -> BusinessRuleDetail:
    return service.create_version(db, actor, business_rule_id, data)


@router.get(
    "/business-rules/{business_rule_id}/versions",
    response_model=BusinessRuleVersionPage,
    summary="List Business Rule versions",
    description="Returns the immutable version history for a Business Rule, newest first.",
)
def list_business_rule_versions(
    business_rule_id: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> BusinessRuleVersionPage:
    return service.history(db, actor, business_rule_id, offset, limit)
