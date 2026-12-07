"""Source-manager APIs for inventory discovery and reviewed scan policy publication."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.assets.schemas import AssetRead
from app.audit.service import set_audit_actor
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
    require_resource_contribution,
)
from app.core.dependencies import CurrentUser, DatabaseSession
from app.source_systems import scan_review
from app.source_systems import scan_service as service
from app.source_systems.catalog_router import router as catalog_router
from app.source_systems.connection_service import _load
from app.source_systems.scan_evaluator import evaluate, matches
from app.source_systems.scan_model import ScanPolicy
from app.source_systems.scan_review import ContainerPage
from app.source_systems.scan_schemas import (
    AssetAssignmentInput,
    AssetImpactPage,
    ContainerInput,
    Decision,
    PolicyInput,
    PolicyRead,
    PreviewRead,
    PublishedSourceRules,
    PublishInput,
    ScopeCountsRead,
)
from app.source_systems.schemas import SourceSystemSyncRunRead

router = APIRouter(prefix="/source-systems/{system_id}", tags=["Source scan policies"])
router.include_router(catalog_router)


@router.get("/published-rules", response_model=PublishedSourceRules)
def published_source_rules(
    system_id: int, db: DatabaseSession, current_user: CurrentUser
) -> PublishedSourceRules:
    # Source configuration authority also protects this cross-team published rule overview.
    from app.source_systems.source_rule_review import published_rules

    source, _ = _load(system_id, db, current_user)
    return published_rules(db, source)


class DraftUpdate(PolicyInput):
    # Clients must acknowledge the exact draft revision they edited.
    revision: int = Field(gt=0)


class RuleTest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ancestors: list[ContainerInput] = Field(min_length=1, max_length=3)


@router.post("/catalog-discovery", response_model=SourceSystemSyncRunRead)
def discover_catalogs(
    system_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    trigger: Literal["manual", "api"] = "manual",
) -> SourceSystemSyncRunRead:
    """Fetch Unity Catalog names immediately without queueing a worker or traversing children."""
    from app.unity_catalog.catalog_discovery import discover_catalogs as fetch

    return fetch(system_id, db, current_user, trigger)


@router.post("/discovery-jobs", response_model=SourceSystemSyncRunRead, status_code=202)
def discover(
    system_id: int, db: DatabaseSession, current_user: CurrentUser
) -> SourceSystemSyncRunRead:
    # Inventory jobs use the durable scan worker but never import Marketplace Assets.
    from app.source_systems.jobs import enqueue_source_sync
    from app.source_systems.operations_service import _ready
    from app.source_systems.scan_logging import emit_scan, scan_identity

    set_audit_actor(db, current_user)
    source, _, _ = _ready(system_id, db, current_user, lock=True)
    run = enqueue_source_sync(source, db, job_kind="discovery")
    identity = scan_identity(run)
    db.commit()
    emit_scan("scan.queued", status="queued", **identity)
    return SourceSystemSyncRunRead.model_validate(run)


@router.get("/discovery-jobs/{run_id}", response_model=SourceSystemSyncRunRead)
def discovery_job(
    system_id: int, run_id: int, db: DatabaseSession, current_user: CurrentUser
) -> SourceSystemSyncRunRead:
    # Job progress uses the same authorization and sanitized diagnostics as imports.
    from app.source_systems.operations_service import read_sync_run

    return read_sync_run(system_id, run_id, db, current_user)


@router.get("/scan-policies", response_model=list[PolicyRead])
def policies(
    system_id: int, db: DatabaseSession, current_user: CurrentUser
) -> list[PolicyRead]:
    # Historical snapshots remain available to explain completed runs.
    _load(system_id, db, current_user)
    return [
        service.read_policy(db, row)
        for row in db.scalars(
            select(ScanPolicy)
            .where(ScanPolicy.source_system_id == system_id)
            .order_by(ScanPolicy.version.desc())
        )
    ]


@router.post("/scan-policies", response_model=PolicyRead, status_code=201)
def create_policy(
    system_id: int, data: PolicyInput, db: DatabaseSession, current_user: CurrentUser
) -> PolicyRead:
    # Each new draft gets the next source-local version.
    return service.save_draft(db, current_user, system_id, data)


@router.put("/scan-policies/{policy_id}", response_model=PolicyRead)
def update_policy(
    system_id: int,
    policy_id: int,
    data: DraftUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> PolicyRead:
    # Replacing both rule sets is atomic; omitted rules are removed only from this draft.
    return service.save_draft(
        db,
        current_user,
        system_id,
        PolicyInput.model_validate(data.model_dump(exclude={"revision"})),
        policy_id,
        data.revision,
    )


@router.delete("/scan-policies/{policy_id}", status_code=204)
def discard_policy(
    system_id: int,
    policy_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    revision: Annotated[int, Query(gt=0)],
) -> Response:
    # Discard requires the reviewed draft revision and never deletes a published version.
    service.discard_draft(db, current_user, system_id, policy_id, revision)
    return Response(status_code=204)


@router.post("/scan-policies/{policy_id}/test", response_model=Decision)
def test_rules(
    system_id: int,
    policy_id: int,
    data: RuleTest,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> Decision:
    # Rule testing has no side effects and shares the worker's evaluator.
    source, _ = _load(system_id, db, current_user)
    record = service.get_policy(db, system_id, policy_id)
    return evaluate(
        service.policy_settings(db, record), data.ancestors, source.data_domain_id
    )


@router.get("/scan-policies/{policy_id}/containers", response_model=ContainerPage)
def decisions(
    system_id: int,
    policy_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    search: Annotated[str, Query(max_length=255)] = "",
    kind: Literal["catalog", "database", "schema"] | None = None,
    eligible: bool | None = None,
    conflict: bool | None = None,
    discovery_run_id: Annotated[int | None, Query(gt=0)] = None,
    parent_id: Annotated[int | None, Query(ge=0)] = None,
    unimported: bool | None = None,
    status: Literal[
        "included", "excluded", "pending", "conflicting", "unmapped", "newly_discovered"
    ]
    | None = None,
) -> ContainerPage:
    # Filtering and summaries operate on server decisions before bounded pagination.
    source, _ = _load(system_id, db, current_user)
    record = service.get_policy(db, system_id, policy_id)
    page = scan_review.container_decisions(db, source, record, kind=kind)
    rows = [
        row
        for row in page.items
        if (not search or search.casefold() in row.name.casefold())
        and (eligible is None or eligible == row.decision.eligible)
        and (conflict is None or conflict == row.decision.conflict)
        and (discovery_run_id is None or discovery_run_id == row.discovery_run_id)
        and (parent_id is None or (row.parent_id or 0) == parent_id)
        and (unimported is None or (row.imported_asset_id is None) == unimported)
        and (
            status is None
            or row.state == status
            or (status == "unmapped" and row.decision.domain_kind == "unassigned")
            or (status == "newly_discovered" and row.newly_discovered)
        )
    ]
    page.items, page.total = rows[offset : offset + limit], len(rows)
    return page


@router.get("/scan-policies/{policy_id}/impacts", response_model=AssetImpactPage)
def impacts(
    system_id: int,
    policy_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    category: Literal[
        "domain_changes", "leaving_scope", "ownership_exceptions"
    ] = "domain_changes",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> AssetImpactPage:
    # Review evidence stays source-authorized even when an Asset is leaving normal discovery.
    source, _ = _load(system_id, db, current_user)
    return scan_review.asset_impacts(
        db,
        source,
        service.get_policy(db, system_id, policy_id),
        category,
        offset,
        limit,
    )


@router.get("/scan-policies/{policy_id}/rule-matches", response_model=ContainerPage)
def rule_matches(
    system_id: int,
    policy_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    category: Literal["scope", "domain"],
    index: Annotated[int, Query(ge=0)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> ContainerPage:
    # Test the saved rule against actual discovered names, then show whole-policy conflicts.
    from fastapi import HTTPException

    source, _ = _load(system_id, db, current_user)
    record = service.get_policy(db, system_id, policy_id)
    settings = service.policy_settings(db, record).settings
    rules = settings.scope_rules if category == "scope" else settings.domain_rules
    if index >= len(rules):
        raise HTTPException(422, "Rule no longer exists; reload the draft")
    page = scan_review.container_decisions(db, source, record)
    rows = [row for row in page.items if matches(rules[index], row)]
    page.items, page.total = rows[offset : offset + limit], len(rows)
    return page


class ScopeCountsInput(BaseModel):
    # Counts must describe the exact draft and grants currently under review.
    model_config = ConfigDict(extra="forbid")
    preview_token: str = Field(min_length=1, max_length=100)


@router.post("/scan-policies/{policy_id}/scope-counts", response_model=ScopeCountsRead)
def live_scope_counts(
    system_id: int,
    policy_id: int,
    data: ScopeCountsInput,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> ScopeCountsRead:
    # This request reads provider metadata only; no queue, inventory writes, policy publication or Asset import.
    from app.source_systems.scope_counts import scope_counts

    return scope_counts(db, current_user, system_id, policy_id, data.preview_token)


@router.post("/scan-policies/{policy_id}/preview", response_model=PreviewRead)
def preview(
    system_id: int, policy_id: int, db: DatabaseSession, current_user: CurrentUser
) -> PreviewRead:
    # The returned token binds this exact draft, inventory and existing-Asset impact.
    source, _ = _load(system_id, db, current_user)
    return service.preview(db, source, service.get_policy(db, system_id, policy_id))


@router.post("/scan-policies/{policy_id}/publish", response_model=PolicyRead)
def publish(
    system_id: int,
    policy_id: int,
    data: PublishInput,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> PolicyRead:
    # Publication recalculates existing scope and assignment in the same transaction.
    return service.publish(
        db, current_user, system_id, policy_id, data.preview_token, data.launch_scan
    )


@router.put("/asset-assignments/{asset_id}")
def assign_asset(
    system_id: int,
    asset_id: int,
    data: AssetAssignmentInput,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> AssetRead:
    # An authorized administrator can override a single Asset without changing platform ownership.
    from fastapi import HTTPException

    from app.assets.history_service import finalize_history_unit, stage_existing
    from app.assets.model import Asset
    from app.authorization import policy as authorization
    from app.domains.model import Domain
    from app.source_systems.model import SourceSystemSyncRun

    set_audit_actor(db, current_user)
    source, _ = _load(system_id, db, current_user, for_update=True)
    if db.scalar(
        select(SourceSystemSyncRun.id).where(
            SourceSystemSyncRun.source_system_id == system_id,
            SourceSystemSyncRun.status.in_(("queued", "running")),
        )
    ):
        raise HTTPException(
            409, "Finish active source jobs before changing assignments"
        )
    if data.domain_id is not None:
        if db.get(Domain, data.domain_id) is None:
            raise HTTPException(422, "Unknown Data Domain")
        if not authorization.can_manage_catalog_domain(
            db, current_user, data.domain_id
        ):
            raise HTTPException(403, "You cannot assign this Data Domain")
    asset = db.scalar(
        select(Asset)
        .where(Asset.id == asset_id, Asset.source_system_id == system_id)
        .with_for_update(of=Asset)
        .execution_options(populate_existing=True, **service.ALL_ASSETS)
    )
    if asset is None:
        raise HTTPException(404, "Asset not found")
    require_resource_contribution(db, current_user, asset)
    record = (
        db.get(ScanPolicy, source.active_scan_policy_id)
        if source.active_scan_policy_id
        else None
    )
    decision = evaluate(
        service.policy_settings(db, record),
        service.chain_for_name(
            source, asset.external_qualified_name, asset.asset_type.code
        ),
        source.data_domain_id,
    )
    destination = (
        data.domain_id
        if data.domain_id is not None
        else decision.domain_id
        if data.mode == "inherited"
        else None
    )
    require_contribution(
        db,
        current_user,
        authorized=True,
        action=CA.EDIT,
        scopes=[ContributionScope(CS.DATA_ASSET, destination)],
    )
    stage_existing(db, asset)
    asset.data_domain_id = data.domain_id
    asset.assignment_mode = "explicit" if data.mode == "domain" else data.mode
    service.resolve_asset(asset, decision, record.id if record else None)
    finalize_history_unit(db)
    db.commit()
    return AssetRead.model_validate(asset)
