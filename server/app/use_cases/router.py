from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    Query,
    Response,
    status,
)

from app.business_terms.explorer import ExplorerGraph, read_use_case_explorer
from app.core.dependencies import (
    DatabaseSession,
    get_current_user,
)
from app.data_use_contracts import service as contract_service
from app.tags.filtering import TagFilters
from app.use_cases import activities, service
from app.use_cases.activities import UseCaseActivityCreate, UseCaseActivityResponse
from app.use_cases.context_suggestions import validate_context
from app.use_cases.model import UseCase
from app.use_cases.overview import overview
from app.use_cases.overview_schemas import OverviewFilters, UseCaseOverviewPage
from app.use_cases.schemas import (
    UseCaseContextDraft,
    UseCaseContextRequest,
    UseCaseContractDataProductPage,
    UseCaseDetailResponse,
    UseCasePageResponse,
    UseCasePatch,
    UseCaseResponse,
    UseCaseWrite,
)
from app.use_cases.strategic_definitions import (
    StrategicDriverCode,
    StrategicImportanceFilter,
)
from app.use_cases.strategic_schemas import StrategicDriverResponse
from app.use_cases.strategy import list_strategic_drivers
from app.users.model import User

router = APIRouter()


@router.get(
    "/use-cases/{use_case_id}/explorer",
    response_model=ExplorerGraph,
    summary="Explore registered Data Products for one Use Case",
    description="Uses the shared Data Explorer contract and bulk traversal. Registered consumption does not establish actual access.",
)
def use_case_explorer(
    use_case_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> ExplorerGraph:
    # The selected Use Case anchors exact registered Product entries and their explicit upstream mappings.
    return read_use_case_explorer(db, current_user, use_case_id)


@router.post("/use-cases/validate-context", response_model=UseCaseContextDraft)
def validate_use_case_context(
    data: UseCaseContextRequest,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> UseCaseContextDraft:
    # Prepare a draft only; creating a Use Case remains a separate explicit save.
    return validate_context(db, data, current_user)


@router.get("/use-cases/overview", response_model=UseCaseOverviewPage)
def use_case_portfolio(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    filters: Annotated[OverviewFilters, Query()],
) -> UseCaseOverviewPage:
    # One authorized portfolio selection serves both catalogue presentations and all KPIs.
    return overview(db, filters)


@router.get("/use-cases", response_model=UseCasePageResponse)
def list_use_cases(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    tag_filter: TagFilters,
    search: Annotated[str, Query(max_length=255)] = "",
    sort: Literal["recent", "name-asc", "name-desc"] = "recent",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 12,
    domain_ids: Annotated[list[int] | None, Query()] = None,
    statuses: Annotated[
        list[Literal["proposed", "active", "retired"]] | None, Query()
    ] = None,
    types: Annotated[list[Literal["offensive", "defensive"]] | None, Query()] = None,
    strategic_importances: Annotated[
        list[StrategicImportanceFilter] | None, Query()
    ] = None,
    strategic_drivers: Annotated[list[StrategicDriverCode] | None, Query()] = None,
) -> UseCasePageResponse:
    return service.list_use_cases(
        db,
        current_user,
        search,
        sort,
        offset,
        limit,
        domain_ids=domain_ids,
        statuses=statuses,
        types=types,
        tag_filter=tag_filter,
        strategic_importances=strategic_importances,
        strategic_drivers=strategic_drivers,
    )


@router.get(
    "/use-cases/strategic-drivers", response_model=list[StrategicDriverResponse]
)
def strategic_driver_catalogue(
    db: DatabaseSession, current_user: Annotated[User, Depends(get_current_user)]
) -> list[StrategicDriverResponse]:
    # Reference data uses the same authenticated read access as Use Cases.
    return list_strategic_drivers(db)


@router.get("/use-cases/{use_case_id}", response_model=UseCaseDetailResponse)
def read_use_case(
    use_case_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> UseCaseDetailResponse:
    use_case = service.read_use_case(use_case_id, db, current_user)
    return service.use_case_detail(use_case, db, current_user)


@router.get(
    "/use-cases/{use_case_id}/contract-data-products",
    response_model=UseCaseContractDataProductPage,
)
def list_contract_data_products(
    use_case_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 5,
) -> UseCaseContractDataProductPage:
    return contract_service.list_use_case_contract_data_products(
        use_case_id, db, current_user, offset=offset, limit=limit
    )


@router.post(
    "/use-cases", response_model=UseCaseResponse, status_code=status.HTTP_201_CREATED
)
def create_use_case(
    data: UseCaseWrite,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> UseCase:
    return service.create_use_case(data, db, current_user)


@router.put("/use-cases/{use_case_id}", response_model=UseCaseResponse)
def update_use_case(
    use_case_id: int,
    data: UseCaseWrite,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> UseCase:
    return service.update_use_case(use_case_id, data, db, current_user)


@router.patch("/use-cases/{use_case_id}", response_model=UseCaseResponse)
def patch_use_case(
    use_case_id: int,
    data: UseCasePatch,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> UseCase:
    # Partial updates share all ownership, governance and assessment validation with PUT.
    return service.update_use_case(use_case_id, data, db, current_user)


@router.get("/use-cases/{use_case_id}/activities")
def list_use_case_activities(
    use_case_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> list[UseCaseActivityResponse]:
    # Read Activities under the same signed-in access policy as the Use Case.
    return activities.list_activities(use_case_id, db, current_user)


@router.post("/use-cases/{use_case_id}/activities", status_code=status.HTTP_201_CREATED)
def create_use_case_activity(
    use_case_id: int,
    data: UseCaseActivityCreate,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> UseCaseActivityResponse:
    # The URL fixes the parent so the form cannot assign an Activity to another Use Case.
    return activities.create_activity(use_case_id, data, db, current_user)


@router.put("/use-cases/{use_case_id}/activities/{activity_id}")
def update_use_case_activity(
    use_case_id: int,
    activity_id: int,
    data: UseCaseActivityCreate,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> UseCaseActivityResponse:
    # Return the updated row so the table can display the saved values immediately.
    return activities.update_activity(use_case_id, activity_id, data, db, current_user)


@router.delete("/use-cases/{use_case_id}/activities/{activity_id}", status_code=204)
def delete_use_case_activity(
    use_case_id: int,
    activity_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Response:
    # A confirmed deletion returns no Activity content.
    activities.delete_activity(use_case_id, activity_id, db, current_user)
    return Response(status_code=204)
