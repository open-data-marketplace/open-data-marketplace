from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    Query,
    Response,
    status,
)

from app.core.dependencies import CurrentUser, DatabaseSession, get_current_user
from app.domains import maturity, service
from app.domains.activity import (
    DomainActivityOperation,
    DomainActivityPage,
    list_domain_activity,
)
from app.domains.feature_scope import (
    DomainFeatureScopeRead,
    DomainFeatureScopeUpdate,
    ExperienceScopesRead,
    ExperienceScopesUpdate,
    read_experience_scopes,
    read_feature_scopes,
    update_experience_scopes,
    update_feature_scopes,
)
from app.domains.model import Domain
from app.domains.schemas import (
    DomainResponse,
    DomainStewardAssignmentCreate,
    DomainStewardAssignmentResponse,
    DomainStewardPersonResponse,
    DomainStewardsResponse,
    DomainWrite,
)
from app.domains.statistics import (
    DomainEditorCounts,
    DomainStatisticsOverview,
    read_domain_editor_counts,
    read_domain_statistics,
)
from app.users.model import User

router = APIRouter()


@router.get("/domains/{domain_id}/activity", response_model=DomainActivityPage)
def read_domain_activity(
    domain_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    response: Response,
    operation: DomainActivityOperation | None = None,
    search: Annotated[str, Query(max_length=200)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> DomainActivityPage:
    # Anonymous catalogue browsing does not expose actor identities or change history.
    response.headers["Cache-Control"] = "no-store"
    return list_domain_activity(
        db,
        current_user,
        domain_id,
        operation=operation,
        search=search,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/domains/{domain_id}/stewards/candidates",
    response_model=list[DomainStewardPersonResponse],
)
def search_domain_steward_candidates(
    domain_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    search: Annotated[str, Query(max_length=120)] = "",
) -> list[DomainStewardPersonResponse]:
    return service.search_domain_steward_candidates(domain_id, search, db, current_user)


@router.get("/domains/{domain_id}/stewards", response_model=DomainStewardsResponse)
def list_domain_stewards(
    domain_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DomainStewardsResponse:
    return service.list_domain_stewards(domain_id, db, current_user)


@router.post(
    "/domains/{domain_id}/stewards",
    response_model=DomainStewardAssignmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_domain_steward(
    domain_id: int,
    data: DomainStewardAssignmentCreate,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DomainStewardAssignmentResponse:
    return service.add_domain_steward(domain_id, data, db, current_user)


@router.delete(
    "/domains/{domain_id}/stewards/{assignment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_domain_steward(
    domain_id: int,
    assignment_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Response:
    service.remove_domain_steward(domain_id, assignment_id, db, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/domains", response_model=DomainResponse, status_code=status.HTTP_201_CREATED
)
def create_domain(
    data: DomainWrite,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Domain:
    return service.create_domain(data, db, current_user)


@router.get("/domains", response_model=list[DomainResponse])
def list_domains(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    root_only: bool = False,
) -> list[Domain]:
    return service.list_domains(db, offset, limit, root_only=root_only)


@router.get("/admin/domains", response_model=list[DomainResponse])
def list_managed_domains(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> list[Domain]:
    return service.list_managed_domains(db, current_user, offset, limit)


@router.get("/domains/{domain_id}", response_model=DomainResponse)
def read_domain(
    domain_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Domain:
    return service.read_domain(domain_id, db, current_user)


@router.put("/domains/{domain_id}", response_model=DomainResponse)
def update_domain(
    domain_id: int,
    data: DomainWrite,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Domain:
    return service.update_domain(domain_id, data, db, current_user)


@router.delete("/domains/{domain_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_domain(
    domain_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Response:
    service.delete_domain(domain_id, db, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/admin/domain-statistics/{domain_id}", response_model=DomainEditorCounts)
def domain_editor_counts(
    domain_id: int, db: DatabaseSession, actor: CurrentUser
) -> DomainEditorCounts:
    """Read the three counts displayed alongside one administrative Domain edit form."""
    return read_domain_editor_counts(db, actor, domain_id)


@router.get("/admin/domain-statistics", response_model=DomainStatisticsOverview)
def domain_statistics(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DomainStatisticsOverview:
    # Serve the full domain inventory only to authenticated administrators.
    return read_domain_statistics(db, current_user)


@router.get(
    "/domains/{domain_id}/maturity-summary",
    response_model=maturity.DomainMaturitySummary,
)
def read_domain_maturity(
    domain_id: int, db: DatabaseSession, actor: CurrentUser
) -> maturity.DomainMaturitySummary:
    """Expose catalogue-visible domain indicators without granting enterprise maturity access."""
    return maturity.summary(db, actor, domain_id)


@router.get(
    "/domains/{domain_id}/maturity/{key}/records",
    response_model=maturity.DomainMaturityRecords,
)
def read_domain_maturity_records(
    domain_id: int,
    key: maturity.DomainMaturityKey,
    db: DatabaseSession,
    actor: CurrentUser,
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
) -> maturity.DomainMaturityRecords:
    """Keep numerator records paginated and subject to the same visibility rules."""
    return maturity.records(db, actor, domain_id, key, offset, limit)


@router.get("/admin/domain-feature-scopes", response_model=list[DomainFeatureScopeRead])
def read_domain_feature_scopes(
    db: DatabaseSession, actor: CurrentUser, response: Response
):
    # Configuration previews are fresh and never alter catalogue behaviour.
    response.headers["Cache-Control"] = "no-store"
    return read_feature_scopes(db, actor)


@router.put("/admin/domain-feature-scopes", response_model=list[DomainFeatureScopeRead])
def save_domain_feature_scopes(
    data: DomainFeatureScopeUpdate, db: DatabaseSession, actor: CurrentUser
):
    # The service owns authorization, conflict checks, audit receipts and the atomic save.
    return update_feature_scopes(db, actor, data)


@router.get("/admin/experience-scopes", response_model=ExperienceScopesRead)
def read_all_experience_scopes(
    db: DatabaseSession, actor: CurrentUser, response: Response
):
    # The settings matrix always displays the latest saved application and domain rows.
    response.headers["Cache-Control"] = "no-store"
    return read_experience_scopes(db, actor)


@router.put("/admin/experience-scopes", response_model=ExperienceScopesRead)
def save_all_experience_scopes(
    data: ExperienceScopesUpdate, db: DatabaseSession, actor: CurrentUser
):
    # One Save changes action commits both levels together.
    return update_experience_scopes(db, actor, data)
