"""Authenticated HTTP operations for application domains."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.application_domains import custodian_service, service
from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import AssetMetadataRole
from app.application_domains.schemas import (
    ApplicationDomainCustodianAssignment,
    ApplicationDomainCustodianCreate,
    ApplicationDomainCustodians,
    ApplicationDomainPerson,
    ApplicationDomainResponse,
    ApplicationDomainSourceSystemPage,
    ApplicationDomainWrite,
)
from app.authorization import policy
from app.core.dependencies import DatabaseSession, get_current_user
from app.users.model import User

router = APIRouter(tags=["Application domains"])


@router.get(
    "/application-domains/{domain_id}/source-systems",
    response_model=ApplicationDomainSourceSystemPage,
)
def application_domain_source_systems(
    domain_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ApplicationDomainSourceSystemPage:
    # Reading associated source identities grants no source-management permissions.
    return service.list_domain_source_systems(domain_id, db, offset, limit)


@router.post(
    "/application-domains",
    response_model=ApplicationDomainResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_application_domain(
    data: ApplicationDomainWrite,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> ApplicationDomain:
    # Establish a domain with a validated owner and parent.
    return service.create_application_domain(data, db, current_user)


@router.get("/application-domains", response_model=list[ApplicationDomainResponse])
def list_application_domains(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> list[ApplicationDomain]:
    # Discover application domains using bounded, stable pages.
    return service.list_application_domains(db, offset, limit)


@router.get(
    "/admin/application-domains", response_model=list[ApplicationDomainResponse]
)
def list_managed_application_domains(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> list[ApplicationDomain]:
    # Keep administrative inventory restricted in the same way as data domains.
    policy.require_admin(current_user)
    return service.list_application_domains(db, offset, limit)


@router.get(
    "/application-domains/{domain_id}", response_model=ApplicationDomainResponse
)
def read_application_domain(
    domain_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> ApplicationDomain:
    # Resolve the canonical metadata for a signed-in reader.
    return service.get_application_domain_or_404(domain_id, db)


@router.put(
    "/application-domains/{domain_id}", response_model=ApplicationDomainResponse
)
def update_application_domain(
    domain_id: int,
    data: ApplicationDomainWrite,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> ApplicationDomain:
    # Apply owner-authorized metadata changes without violating branch depth.
    return service.update_application_domain(domain_id, data, db, current_user)


@router.delete(
    "/application-domains/{domain_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_application_domain(
    domain_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Response:
    # Remove the authorized application domain and its descendants together.
    service.delete_application_domain(domain_id, db, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/application-domains/{domain_id}/custodians/candidates",
    response_model=list[ApplicationDomainPerson],
)
def search_application_domain_custodian_candidates(
    domain_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    search: Annotated[str, Query(max_length=120)] = "",
    role: AssetMetadataRole = "data_custodian",
) -> list[ApplicationDomainPerson]:
    # Responsible owners select enabled people who are not already assigned this role in this domain.
    return custodian_service.search_candidates(
        domain_id, search, db, current_user, role
    )


@router.get(
    "/application-domains/{domain_id}/custodians",
    response_model=ApplicationDomainCustodians,
)
def list_application_domain_custodians(
    domain_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> ApplicationDomainCustodians:
    # Readers see the accountable owner and the technical custodian assignments together.
    return custodian_service.read_custodians(domain_id, db, current_user)


@router.post(
    "/application-domains/{domain_id}/custodians",
    response_model=ApplicationDomainCustodianAssignment,
    status_code=status.HTTP_201_CREATED,
)
def add_application_domain_custodian(
    domain_id: int,
    data: ApplicationDomainCustodianCreate,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> ApplicationDomainCustodianAssignment:
    # The service checks current ownership under a database lock before assigning custody.
    return custodian_service.add_custodian(domain_id, data, db, current_user)


@router.delete(
    "/application-domains/{domain_id}/custodians/{assignment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_application_domain_custodian(
    domain_id: int,
    assignment_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    role: AssetMetadataRole = "data_custodian",
) -> Response:
    # Remove only the requested technical responsibility belonging to this exact application domain.
    custodian_service.remove_custodian(domain_id, assignment_id, db, current_user, role)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
