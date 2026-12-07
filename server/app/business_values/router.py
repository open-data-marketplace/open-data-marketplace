"""Authenticated HTTP operations for individual Use Case benefits."""

from fastapi import APIRouter, HTTPException, Request, Response

from app.agent.admission import GenerationAdmissionDependency
from app.agent.settings import agent_settings
from app.business_terms.service import parse_if_match
from app.business_values import service, suggestions
from app.business_values.model import BusinessValue
from app.business_values.schemas import (
    BusinessValueCreate,
    BusinessValuePatch,
    BusinessValueResponse,
    BusinessValueSuggestionRequest,
    BusinessValueSuggestions,
)
from app.core.dependencies import CurrentUser, DatabaseSession, IfMatch

router = APIRouter()


def with_etag(value: BusinessValue, response: Response) -> BusinessValue:
    # Return the concurrency token alongside the benefit representation.
    response.headers["ETag"] = f'"{value.row_version}"'
    return value


@router.get(
    "/use-cases/{use_case_id}/business-values",
    response_model=list[BusinessValueResponse],
)
def list_values(
    use_case_id: int, db: DatabaseSession, current_user: CurrentUser
) -> list[BusinessValue]:
    # Browse the benefits belonging to this Use Case only.
    return service.list_values(use_case_id, db, current_user)


@router.post(
    "/use-cases/{use_case_id}/business-values",
    response_model=BusinessValueResponse,
    status_code=201,
)
def create_value(
    use_case_id: int,
    data: BusinessValueCreate,
    response: Response,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> BusinessValue:
    # Save one complete benefit under the selected Use Case.
    return with_etag(
        service.create_value(use_case_id, data, db, current_user), response
    )


@router.get("/business-values/{identifier}", response_model=BusinessValueResponse)
def read_value(
    identifier: int, response: Response, db: DatabaseSession, current_user: CurrentUser
) -> BusinessValue:
    # Supply current details and the version required for subsequent writes.
    return with_etag(service.read_value(identifier, db, current_user), response)


@router.patch("/business-values/{identifier}", response_model=BusinessValueResponse)
def update_value(
    identifier: int,
    data: BusinessValuePatch,
    response: Response,
    db: DatabaseSession,
    current_user: CurrentUser,
    if_match: IfMatch = None,
) -> BusinessValue:
    # Preserve omitted values while enforcing the caller's last-read version.
    return with_etag(
        service.update_value(
            identifier, data, parse_if_match(if_match), db, current_user
        ),
        response,
    )


@router.delete("/business-values/{identifier}", status_code=204)
def delete_value(
    identifier: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    if_match: IfMatch = None,
) -> Response:
    # Permanent removal returns no benefit content.
    service.delete_value(identifier, parse_if_match(if_match), db, current_user)
    return Response(status_code=204)


@router.post(
    "/use-cases/{use_case_id}/business-values/suggest",
    response_model=BusinessValueSuggestions,
)
async def suggest_values(
    data: BusinessValueSuggestionRequest,
    request: Request,
    context: suggestions.SuggestionContextDependency,
    admission: GenerationAdmissionDependency,
) -> BusinessValueSuggestions:
    # Context authorization completes before readiness or any provider work; proposals never save benefits.
    settings = agent_settings()
    model = getattr(request.app.state, "agent_model", None)
    if not settings.ready or model is None:
        raise HTTPException(
            503,
            "Business value suggestions are unavailable. Ask an administrator to configure Marketplace AI.",
        )
    return await suggestions.suggest(context, data, model, settings, admission)
