"""Authorized delegated group APIs; no connection credentials are returned here."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, TypeAdapter
from sqlalchemy import select

from app.core.dependencies import CurrentUser, DatabaseSession
from app.source_systems import filter_group_service as service
from app.source_systems.access import can_manage_source_system
from app.source_systems.filter_group_model import (
    FilterGroup,
    FilterGroupMember,
    FilterGroupPolicy,
)
from app.source_systems.filter_group_schemas import (
    FilterGroupPage,
    FilterGroupPolicyRead,
    FilterPreviewInput,
    FilterPreviewRead,
    GroupActivity,
    GroupDraftInput,
    GroupInput,
    GroupMemberOptions,
    GroupMembersInput,
    GroupPreview,
    GroupRead,
    GroupRunResults,
    GroupSaveInput,
    GroupUpdate,
    GroupWorkspace,
)
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.scan_evaluator import connection_domain_id, matches
from app.source_systems.scan_schemas import AssetImpactPage, PublishInput

router = APIRouter(
    prefix="/source-systems/{system_id}/filter-groups",
    tags=["Delegated source mappings"],
)


@router.get("", response_model=list[GroupRead])
def list_groups(
    system_id: int, db: DatabaseSession, user: CurrentUser
) -> list[GroupRead]:
    # Members see their own groups; administrators can review every group on this source.
    source = service.source_for(db, user, system_id)
    if not service.can_read_source_system_filter_groups(db, user, source):
        raise HTTPException(403, "No delegated group access")
    query = select(FilterGroup).where(
        FilterGroup.source_system_id == system_id,
        FilterGroup.deleted_at.is_(None),
    )
    if connection_domain_id(source.source_type, source.data_domain_id) is not None:
        query = query.where(FilterGroup.domain_id == source.data_domain_id)
    if not can_manage_source_system(db, user, source):
        query = query.where(
            FilterGroup.id.in_(
                select(FilterGroupMember.group_id).where(
                    FilterGroupMember.user_id == user.id
                )
            )
        )
    return [
        service.read_group(db, user, source, row)
        for row in db.scalars(query.order_by(FilterGroup.id))
    ]


@router.post("/workspace/connection-domain", response_model=GroupRead)
def connection_group(
    system_id: int, db: DatabaseSession, user: CurrentUser
) -> GroupRead:
    # Explicit initialization keeps workspace GET requests read-only and membership checks authoritative.
    return service.ensure_connection_group(db, user, system_id)


@router.post("", response_model=GroupRead, status_code=201)
def create_group(
    system_id: int, data: GroupInput, db: DatabaseSession, user: CurrentUser
) -> GroupRead:
    # Administrators connect an inclusion before authorizing people to add filters.
    return service.manage_group(db, user, system_id, data)


@router.get("/{group_id}", response_model=GroupRead)
def get_group(
    system_id: int, group_id: int, db: DatabaseSession, user: CurrentUser
) -> GroupRead:
    # Detail responses carry live operation capabilities.
    source, group = service.group_for(db, user, system_id, group_id)
    return service.read_group(db, user, source, group)


@router.put("/{group_id}", response_model=GroupRead)
def update_group(
    system_id: int,
    group_id: int,
    data: GroupUpdate,
    db: DatabaseSession,
    user: CurrentUser,
) -> GroupRead:
    # Disabling retains ownership reservations and immediately reconciles retained Assets.
    return service.manage_group(db, user, system_id, data, group_id)


@router.put("/{group_id}/members", response_model=GroupRead)
def set_members(
    system_id: int,
    group_id: int,
    data: GroupMembersInput,
    db: DatabaseSession,
    user: CurrentUser,
) -> GroupRead:
    # Source administrators explicitly choose who may publish additional filters.
    return service.set_members(db, user, system_id, group_id, data)


@router.delete("/{group_id}", status_code=204)
def delete_group(
    system_id: int,
    group_id: int,
    db: DatabaseSession,
    user: CurrentUser,
    revision: int = Query(gt=0),
) -> Response:
    # Deletion acknowledges the reviewed revision and restores source-level scope without this group's filters.
    service.delete_group(db, user, system_id, group_id, revision)
    return Response(status_code=204)


@router.get("/{group_id}/member-options", response_model=GroupMemberOptions)
def member_options(
    system_id: int,
    group_id: int,
    db: DatabaseSession,
    user: CurrentUser,
    search: str = Query(default="", max_length=255),
    limit: int = Query(default=20, ge=1, le=50),
) -> GroupMemberOptions:
    # Only administrators browse enabled people when maintaining this group's explicit editor list.
    return service.member_options(db, user, system_id, group_id, search, limit)


@router.get("/{group_id}/policies", response_model=list[FilterGroupPolicyRead])
def history(
    system_id: int, group_id: int, db: DatabaseSession, user: CurrentUser
) -> list[FilterGroupPolicyRead]:
    # Editors load only the active configuration; historical versions remain administrator-only.
    source, group = service.group_for(db, user, system_id, group_id)
    query = select(FilterGroupPolicy).where(FilterGroupPolicy.group_id == group_id)
    if not can_manage_source_system(db, user, source):
        query = query.where(FilterGroupPolicy.id == group.active_policy_id)
    return [
        FilterGroupPolicyRead.model_validate(row)
        for row in db.scalars(query.order_by(FilterGroupPolicy.version.desc()))
    ]


@router.put("/{group_id}/filters", response_model=FilterGroupPolicyRead)
def save_filters(
    system_id: int,
    group_id: int,
    data: GroupSaveInput,
    db: DatabaseSession,
    user: CurrentUser,
) -> FilterGroupPolicyRead:
    # Authorized users validate and apply exclusions immediately without a draft/publication round trip.
    return service.save_filters(db, user, system_id, group_id, data)


@router.post(
    "/{group_id}/policies", response_model=FilterGroupPolicyRead, status_code=201
)
def create_draft(
    system_id: int,
    group_id: int,
    data: GroupDraftInput,
    db: DatabaseSession,
    user: CurrentUser,
) -> FilterGroupPolicyRead:
    # Draft creation acknowledges the current group and inclusion.
    return service.save_policy(db, user, system_id, group_id, data)


@router.put("/{group_id}/policies/{policy_id}", response_model=FilterGroupPolicyRead)
def update_draft(
    system_id: int,
    group_id: int,
    policy_id: int,
    data: GroupDraftInput,
    db: DatabaseSession,
    user: CurrentUser,
) -> FilterGroupPolicyRead:
    # Revision guards reject concurrent edits and published versions.
    return service.save_policy(db, user, system_id, group_id, data, policy_id)


@router.delete("/{group_id}/policies/{policy_id}", status_code=204)
def discard_draft(
    system_id: int,
    group_id: int,
    policy_id: int,
    revision: int,
    db: DatabaseSession,
    user: CurrentUser,
) -> Response:
    # Discard affects only an acknowledged draft; published group history is retained.
    service.group_for(db, user, system_id, group_id, edit=True)
    with service.mutation(db, user, system_id):
        service.group_for(db, user, system_id, group_id, edit=True)
        row = service.policy_for(db, system_id, group_id, policy_id, user)
        if row.status != "draft" or row.revision != revision:
            raise HTTPException(409, "Published or stale policy cannot be discarded")
        db.delete(row)
    return Response(status_code=204)


@router.get(
    "/{group_id}/policies/{policy_id}/containers", response_model=FilterGroupPage
)
def containers(
    system_id: int,
    group_id: int,
    policy_id: int,
    db: DatabaseSession,
    user: CurrentUser,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=250),
    search: str = Query("", max_length=255),
) -> FilterGroupPage:
    # Server-side pagination exposes decisions only within this group's effective boundary.
    return service.decisions(
        db, user, system_id, group_id, policy_id, offset, limit, search
    )


@router.get(
    "/{group_id}/policies/{policy_id}/rule-test", response_model=FilterGroupPage
)
def rule_test(
    system_id: int,
    group_id: int,
    policy_id: int,
    category: Literal["scope"],
    index: int,
    db: DatabaseSession,
    user: CurrentUser,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=250),
) -> FilterGroupPage:
    # Test actual discovered names using the same evaluator and conflict explanations as scans.
    service.group_for(db, user, system_id, group_id)
    row = service.policy_for(db, system_id, group_id, policy_id, user)
    from app.source_systems.scan_schemas import FilterGroupPolicyInput

    settings = FilterGroupPolicyInput.model_validate(row.settings)
    rules = settings.scope_rules
    if not 0 <= index < len(rules):
        raise HTTPException(404, "Rule not found")
    page = service.decisions(db, user, system_id, group_id, policy_id, 0, 2**31)
    matched = [item for item in page.items if matches(rules[index], item.container)]
    return FilterGroupPage(items=matched[offset : offset + limit], total=len(matched))


@router.post("/{group_id}/policies/{policy_id}/preview", response_model=GroupPreview)
def preview(
    system_id: int,
    group_id: int,
    policy_id: int,
    db: DatabaseSession,
    user: CurrentUser,
) -> GroupPreview:
    # Impact reports container counts and actual retained Asset changes; future new Assets remain unknown.
    return service.preview(db, user, system_id, group_id, policy_id)


@router.post(
    "/{group_id}/policies/{policy_id}/publish", response_model=FilterGroupPolicyRead
)
def publish(
    system_id: int,
    group_id: int,
    policy_id: int,
    data: PublishInput,
    db: DatabaseSession,
    user: CurrentUser,
) -> FilterGroupPolicyRead:
    # Connection and scan execution remain a source-administration responsibility.
    if data.launch_scan:
        raise HTTPException(
            422, "Launch scans using the authorized Source System scan endpoint"
        )
    return service.publish(db, user, system_id, group_id, policy_id, data.preview_token)


class GroupRunRead(BaseModel):
    results: GroupRunResults
    id: int
    source_policy_id: int | None
    group_policy_id: int | None
    status: str
    job_kind: str


@router.get("/{group_id}/runs", response_model=list[GroupRunRead])
def runs(
    system_id: int,
    group_id: int,
    db: DatabaseSession,
    user: CurrentUser,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=250),
) -> list[GroupRunRead]:
    # Return this group's pinned version without revealing other groups' configuration.
    from app.source_systems.filter_group_schemas import DelegationSnapshot

    _, current_group = service.group_for(db, user, system_id, group_id, admin=True)
    result = []
    for row in db.scalars(
        select(SourceSystemSyncRun)
        .where(
            SourceSystemSyncRun.source_system_id == system_id,
            SourceSystemSyncRun.mapping_snapshot.is_not(None),
            SourceSystemSyncRun.created_at >= current_group.created_at,
        )
        .order_by(SourceSystemSyncRun.id.desc())
    ):
        snap = DelegationSnapshot.model_validate(row.mapping_snapshot)
        group = next((item for item in snap.groups if item.group_id == group_id), None)
        if group is not None:
            result.append(
                GroupRunRead(
                    results=TypeAdapter(dict[str, GroupRunResults])
                    .validate_python(
                        (row.scope_json or {}).get(
                            "filter_group_results",
                            (row.scope_json or {}).get("mapping_group_results", {}),
                        )
                    )
                    .get(str(group_id), GroupRunResults()),
                    id=row.id,
                    source_policy_id=row.scan_policy_id,
                    group_policy_id=group.policy_id,
                    status=row.status,
                    job_kind=row.job_kind,
                )
            )
    return result[offset : offset + limit]


@router.get("/{group_id}/policies/{policy_id}/impacts", response_model=AssetImpactPage)
def impacts(
    system_id: int,
    group_id: int,
    policy_id: int,
    category: Literal["domain_changes", "leaving_scope", "ownership_exceptions"],
    db: DatabaseSession,
    user: CurrentUser,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=250),
) -> AssetImpactPage:
    # Pagination returns affected retained Assets and exact evaluator reasons, not predicted new counts.
    return service.impacts(
        db, user, system_id, group_id, policy_id, category, offset, limit
    )


@router.get("/workspace/summary", response_model=GroupWorkspace)
def workspace(system_id: int, db: DatabaseSession, user: CurrentUser) -> GroupWorkspace:
    # Current matching catalogs replace manually maintained reservations and expose no hidden groups.
    source = service.source_for(db, user, system_id)
    groups = list_groups(system_id, db, user)
    admin = can_manage_source_system(db, user, source)
    return GroupWorkspace(
        groups=groups,
        can_create=admin
        and connection_domain_id(source.source_type, source.data_domain_id) is None,
        can_view_platform_policy=admin
        and connection_domain_id(source.source_type, source.data_domain_id) is None,
        delegated_catalogs=sum(group.scope_count for group in groups),
        boundary_conflicts=0,
        inclusion_rules=service.source_rules(db, source) if admin else [],
    )


@router.get("/{group_id}/decisions", response_model=FilterGroupPage)
def current_decisions(
    system_id: int,
    group_id: int,
    db: DatabaseSession,
    user: CurrentUser,
    policy_id: int | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=250),
    search: str = Query("", max_length=255),
    status: Literal["", "included", "excluded", "pending", "conflicting"] = "",
    parent_identity: str | None = None,
    context: bool = False,
) -> FilterGroupPage:
    # Pagination, status filters and tree expansion all use evaluated server decisions.
    return service.decisions(
        db,
        user,
        system_id,
        group_id,
        policy_id,
        offset,
        limit,
        search,
        status,
        parent_identity,
        context,
    )


@router.get("/{group_id}/activity", response_model=list[GroupActivity])
def activity(
    system_id: int,
    group_id: int,
    db: DatabaseSession,
    user: CurrentUser,
    offset: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=100),
    category: Literal[
        "all", "filter_policies", "filter_group", "authorized_users"
    ] = "all",
) -> list[GroupActivity]:
    # Category filtering and stable ordering precede pagination across the authorized group's history.
    from app.source_systems.filter_group_history import group_activity

    return group_activity(db, user, system_id, group_id, offset, limit, category)


@router.post("/{group_id}/filter-preview", response_model=FilterPreviewRead)
def filter_preview(
    system_id: int,
    group_id: int,
    data: FilterPreviewInput,
    db: DatabaseSession,
    user: CurrentUser,
) -> FilterPreviewRead:
    # Candidate previews are authorized metadata reads, separate from draft saves and publication receipts.
    from app.source_systems.filter_group_preview import preview_filter

    return preview_filter(db, user, system_id, group_id, data)
