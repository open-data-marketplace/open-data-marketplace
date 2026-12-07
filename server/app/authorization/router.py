from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query

from app.authorization import policy
from app.authorization.capabilities import (
    effective_capabilities,
    effective_capabilities_for_domains,
    effective_capabilities_for_resources,
)
from app.authorization.permission_reference import PERMISSION_REFERENCE
from app.authorization.schemas import (
    EffectiveCapabilities,
    EffectiveCapabilitiesPage,
    PermissionReference,
    ResourceType,
)
from app.core.dependencies import CurrentUser, DatabaseSession

router = APIRouter(prefix="/authorization", tags=["authorization"])


@router.get("/capabilities/domains", response_model=EffectiveCapabilitiesPage)
def read_domain_capabilities(
    db: DatabaseSession,
    current_user: CurrentUser,
    resource_type: Literal[
        "data_product",
        "glossary",
        "collection",
        "business_object",
        "business_attribute",
        "use_case",
        "data_issue",
        "logical_data_model",
        "business_rule",
        "critical_data_element",
    ],
    domain_ids: Annotated[list[int], Query(min_length=1, max_length=100)],
) -> EffectiveCapabilitiesPage:
    # Bound editor capability lookups and reject invalid domain identities before querying.
    if any(identifier <= 0 for identifier in domain_ids):
        raise HTTPException(status_code=422, detail="Domain IDs must be positive")
    return effective_capabilities_for_domains(
        db, current_user, resource_type, domain_ids
    )


@router.get("/capabilities", response_model=EffectiveCapabilities)
def read_effective_capabilities(
    db: DatabaseSession,
    current_user: CurrentUser,
    resource_type: ResourceType,
    resource_id: Annotated[int | None, Query(gt=0)] = None,
    domain_id: Annotated[int | None, Query(gt=0)] = None,
    glossary_id: Annotated[int | None, Query(gt=0)] = None,
    data_product_id: Annotated[int | None, Query(gt=0)] = None,
    source_system_id: Annotated[int | None, Query(gt=0)] = None,
) -> EffectiveCapabilities:
    return effective_capabilities(
        db,
        current_user,
        resource_type,
        resource_id=resource_id,
        domain_id=domain_id,
        glossary_id=glossary_id,
        data_product_id=data_product_id,
        source_system_id=source_system_id,
    )


@router.get("/capabilities/batch", response_model=EffectiveCapabilitiesPage)
def read_effective_capabilities_for_resources(
    db: DatabaseSession,
    current_user: CurrentUser,
    resource_type: ResourceType,
    resource_ids: Annotated[list[int], Query(min_length=1, max_length=100)],
) -> EffectiveCapabilitiesPage:
    if any(resource_id <= 0 for resource_id in resource_ids):
        raise HTTPException(status_code=422, detail="Resource IDs must be positive")
    return effective_capabilities_for_resources(
        db, current_user, resource_type, resource_ids
    )


@router.get("/permission-reference", response_model=PermissionReference)
def read_permission_reference(current_user: CurrentUser) -> PermissionReference:
    # Use the same administrator boundary as the managed Users overview.
    policy.require_admin(current_user)
    return PERMISSION_REFERENCE
