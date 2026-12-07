"""Source-authorized compact catalog worklist and atomic draft operations."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.core.dependencies import CurrentUser, DatabaseSession
from app.source_systems import catalog_editor_service, catalog_service
from app.source_systems.catalog_schemas import (
    CatalogEditorRead,
    CatalogEditorUpdate,
    CatalogMutation,
    CatalogOperation,
    CatalogRulePreview,
    CatalogWorklist,
    Category,
)

router = APIRouter()


@router.get(
    "/scan-policies/{policy_id}/catalog-review/snapshot", response_model=CatalogWorklist
)
def snapshot(
    system_id: int,
    policy_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> CatalogWorklist:
    # One catalog-only response supports local search, filtering and pagination.
    return catalog_service.worklist(
        db, current_user, system_id, policy_id, "all", "", 0, None
    )


@router.post(
    "/scan-policies/{policy_id}/catalog-review/snapshot", response_model=CatalogWorklist
)
def candidate_snapshot(
    system_id: int,
    policy_id: int,
    data: CatalogOperation,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> CatalogWorklist:
    # Explicit validation uses the scanner evaluator for every staged rule, without saving.
    return catalog_service.worklist(
        db, current_user, system_id, policy_id, "all", "", 0, None, proposal=data
    )


@router.get("/scan-policies/{policy_id}/catalog-review", response_model=CatalogWorklist)
def worklist(
    system_id: int,
    policy_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    category: Category = "needs_review",
    search: Annotated[str, Query(max_length=255)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 15,
) -> CatalogWorklist:
    # Global counts accompany every authorized filtered page.
    return catalog_service.worklist(
        db, current_user, system_id, policy_id, category, search, offset, limit
    )


@router.post(
    "/scan-policies/{policy_id}/catalog-review/preview",
    response_model=CatalogRulePreview,
)
def preview(
    system_id: int,
    policy_id: int,
    data: CatalogOperation,
    db: DatabaseSession,
    current_user: CurrentUser,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> CatalogRulePreview:
    # A proposed logical rule is evaluated without saving it.
    return catalog_service.preview_operation(
        db, current_user, system_id, policy_id, data, offset, limit
    )


@router.post(
    "/scan-policies/{policy_id}/catalog-review", response_model=CatalogMutation
)
def mutate(
    system_id: int,
    policy_id: int,
    data: CatalogOperation,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> CatalogMutation:
    # Save and Undo share the same revision and domain-authorization checks.
    return catalog_service.save_operation(db, current_user, system_id, policy_id, data)


@router.get(
    "/scan-policies/{policy_id}/catalog-editor", response_model=CatalogEditorRead
)
def editor(
    system_id: int, policy_id: int, db: DatabaseSession, current_user: CurrentUser
) -> CatalogEditorRead:
    # Private incomplete work remains separate from the shared executable draft.
    return catalog_editor_service.get(db, current_user, system_id, policy_id)


@router.put(
    "/scan-policies/{policy_id}/catalog-editor", response_model=CatalogEditorRead
)
def save_editor(
    system_id: int,
    policy_id: int,
    data: CatalogEditorUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> CatalogEditorRead:
    # A revision-guarded null content explicitly discards unfinished editor work.
    return catalog_editor_service.save(db, current_user, system_id, policy_id, data)
