"""Administration of Source Systems (where technical Assets originate)."""

from ipaddress import ip_address
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, aliased

from app.application_domains.model import ApplicationDomain
from app.application_domains.schemas import ApplicationDomainReference
from app.application_domains.scope import owner_domain_ids
from app.assets.history_service import finalize_history_unit, stage_existing_many
from app.assets.model import Asset, AssetRelationship, AssetType
from app.assets.service import _commit, _reject_nulls
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
)
from app.connectors import create_default_registry
from app.domains.model import Domain
from app.source_systems.access import (
    creation_domain_id,
    require_destination_domain,
    require_source_creation,
    require_source_management,
    require_source_operation,
)
from app.source_systems.filter_group_model import FilterGroup, FilterGroupMember
from app.source_systems.model import (
    MANUAL_SOURCE_TYPE,
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.source_systems.schemas import (
    SourceRelationshipCountRead,
    SourceSystemCatalogueRead,
    SourceSystemCodeAvailability,
    SourceSystemCreate,
    SourceSystemDataDomain,
    SourceSystemDetailRead,
    SourceSystemFilterOptions,
    SourceSystemManagementOptions,
    SourceSystemPageResponse,
    SourceSystemRead,
    SourceSystemSortKey,
    SourceSystemSyncRunRead,
    SourceSystemUpdate,
    SourceTypeOption,
    TechnicalAssetCounts,
)
from app.users.model import User

SOURCE_SYSTEM_MANAGER_ROLES = {"admin"}
NON_NULLABLE_FIELDS = {"code", "name", "source_type", "is_active"}
FROZEN_WHEN_IN_USE = ("code", "source_type")
MANAGE_MESSAGE = "You cannot manage source systems"

# Suggested platforms for the UI. `source_type` is free-form, so unlisted values
# that exist in the database are still offered (see `read_filter_options`).
KNOWN_SOURCE_TYPES: tuple[SourceTypeOption, ...] = (
    SourceTypeOption(code="databricks_unity_catalog", name="Databricks Unity Catalog"),
    SourceTypeOption(code="odbc", name="Generic ODBC"),
    SourceTypeOption(code="sql_server", name="SQL Server"),
    SourceTypeOption(code="power_bi", name="Power BI"),
    SourceTypeOption(code="oracle", name="Oracle"),
    SourceTypeOption(code="file_system", name="File system"),
    SourceTypeOption(code="api", name="API"),
    SourceTypeOption(code=MANUAL_SOURCE_TYPE, name="Manual"),
    SourceTypeOption(code="other", name="Other"),
)


def source_catalogue_read(
    system: SourceSystem, asset_count: int
) -> SourceSystemCatalogueRead:
    # Resolve catalogue identity and business context without consulting operational settings.
    return SourceSystemCatalogueRead(
        id=system.id,
        code=system.code,
        name=system.name,
        source_type=system.source_type,
        environment=system.environment,
        is_active=system.is_active,
        description=system.description,
        external_url=system.external_url,
        application_owner_id=system.application_owner_id,
        application_domain_id=system.application_domain_id,
        application_domain_name=system.application_domain.name
        if system.application_domain is not None
        else None,
        data_domain_id=system.data_domain_id,
        data_domain_name=system.data_domain.name
        if system.data_domain is not None
        else None,
        asset_count=asset_count,
        created_at=system.created_at,
        updated_at=system.updated_at,
    )


def _to_read(system: SourceSystem, asset_count: int) -> SourceSystemRead:
    # Operator-facing source records also carry the current scan policy identifier.
    return SourceSystemRead(
        **source_catalogue_read(system, asset_count).model_dump(),
        active_scan_policy_id=system.active_scan_policy_id,
    )


def _count_assets(
    system_id: int, db: Session, *, include_excluded: bool = False
) -> int:
    return (
        db.scalar(
            select(func.count(Asset.id))
            .where(Asset.source_system_id == system_id)
            .execution_options(include_excluded_assets=include_excluded)
        )
        or 0
    )


def list_source_systems(
    db: Session,
    *,
    search: str,
    source_types: list[str] | None,
    environments: list[str] | None,
    active: bool | None,
    offset: int,
    limit: int,
    sort_by: SourceSystemSortKey = "name",
    sort_direction: Literal["asc", "desc"] = "asc",
    data_domain_id: int | Literal["null"] | None = None,
    application_domain_id: int | Literal["null"] | None = None,
    managed_domain_ids: set[int] | None = None,
    filter_group_user_id: int | None = None,
) -> SourceSystemPageResponse:
    conditions = []
    # Management overviews filter before counts and pagination; ordinary catalogue reads remain global.
    if managed_domain_ids is not None:
        managed = SourceSystem.application_domain_id.in_(managed_domain_ids)
        if filter_group_user_id is not None:
            # Explicit editors can reach their source's workspace without gaining source-operation rights.
            managed = or_(
                managed,
                SourceSystem.id.in_(
                    select(FilterGroup.source_system_id)
                    .join(
                        FilterGroupMember, FilterGroupMember.group_id == FilterGroup.id
                    )
                    .where(
                        FilterGroupMember.user_id == filter_group_user_id,
                        FilterGroup.deleted_at.is_(None),
                    )
                ),
            )
        conditions.append(managed)
    term = search.strip()
    if term:
        conditions.append(
            or_(
                SourceSystem.name.contains(term, autoescape=True),
                SourceSystem.code.contains(term, autoescape=True),
                SourceSystem.description.contains(term, autoescape=True),
            )
        )
    if source_types:
        conditions.append(SourceSystem.source_type.in_(source_types))
    if environments:
        conditions.append(SourceSystem.environment.in_(environments))
    if active is not None:
        conditions.append(SourceSystem.is_active.is_(active))
    # Omission includes every source; explicit null selects only enterprise capabilities.
    if data_domain_id == "null":
        conditions.append(SourceSystem.data_domain_id.is_(None))
    elif data_domain_id is not None:
        conditions.append(SourceSystem.data_domain_id == data_domain_id)
    # Apply application context independently and before counting or pagination.
    if application_domain_id == "null":
        conditions.append(SourceSystem.application_domain_id.is_(None))
    elif application_domain_id is not None:
        conditions.append(SourceSystem.application_domain_id == application_domain_id)
    total = (
        db.scalar(select(func.count()).select_from(SourceSystem).where(*conditions))
        or 0
    )
    # One grouped query for all counts on the page avoids N+1 lookups.
    counts = (
        select(Asset.source_system_id, func.count(Asset.id).label("asset_count"))
        .where(Asset.source_system_id.is_not(None))
        .group_by(Asset.source_system_id)
        .subquery()
    )
    asset_count = func.coalesce(counts.c.asset_count, 0)
    sort_columns = {
        "name": SourceSystem.name,
        "source_type": SourceSystem.source_type,
        "environment": SourceSystem.environment,
        "asset_count": asset_count,
        "is_active": SourceSystem.is_active,
        "updated_at": SourceSystem.updated_at,
    }
    column = sort_columns[sort_by]
    ordering = column.desc() if sort_direction == "desc" else column.asc()
    rows = db.execute(
        select(SourceSystem, asset_count)
        .outerjoin(counts, counts.c.source_system_id == SourceSystem.id)
        .where(*conditions)
        .order_by(ordering, SourceSystem.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return SourceSystemPageResponse(
        items=[_to_read(system, int(count)) for system, count in rows], total=total
    )


def read_filter_options(db: Session) -> SourceSystemFilterOptions:
    # Reuse the available profiles for labels and setup choices without probing drivers twice.
    profiles = create_default_registry().configurations()
    known = {option.code: option for option in KNOWN_SOURCE_TYPES}
    for profile in profiles:
        # Expose configured setup variants without treating historical aliases as extra connectors.
        for choice in profile.source_type_choices:
            known[choice.value] = SourceTypeOption(code=choice.value, name=choice.label)
        if not profile.source_type_choices:
            known[profile.code] = SourceTypeOption(code=profile.code, name=profile.name)
    in_use = db.scalars(select(SourceSystem.source_type).distinct()).all()
    for code in in_use:
        known.setdefault(
            code, SourceTypeOption(code=code, name=code.replace("_", " ").title())
        )
    environments = db.scalars(
        select(SourceSystem.environment)
        .where(SourceSystem.environment.is_not(None))
        .distinct()
        .order_by(SourceSystem.environment)
    ).all()
    return SourceSystemFilterOptions(
        source_types=sorted(known.values(), key=lambda option: option.name),
        connector_configurations=profiles,
        environments=[value for value in environments if value is not None],
        data_domains=[
            SourceSystemDataDomain.model_validate(domain)
            for domain in db.scalars(
                select(Domain).order_by(Domain.name, Domain.id)
            ).all()
        ],
    )


def get_source_system(system_id: int, db: Session) -> SourceSystem:
    system = db.get(SourceSystem, system_id)
    if system is None:
        raise HTTPException(status_code=404, detail="Source system not found")
    return system


def read_source_system(system_id: int, db: Session) -> SourceSystemRead:
    system = get_source_system(system_id, db)
    return _to_read(system, _count_assets(system.id, db))


def relationship_count_statement(system_id: int):
    # Disjoint endpoint sets count internal/self links once without a global OR, sort or deduplication.
    origin = aliased(Asset)
    destination = aliased(Asset)
    outgoing = (
        select(func.count())
        .select_from(AssetRelationship)
        .join(Asset, Asset.id == AssetRelationship.source_asset_id)
        .where(Asset.source_system_id == system_id)
    )
    incoming = (
        select(func.count())
        .select_from(AssetRelationship)
        .join(destination, destination.id == AssetRelationship.target_asset_id)
        .join(origin, origin.id == AssetRelationship.source_asset_id)
        .where(
            destination.source_system_id == system_id,
            origin.source_system_id.is_distinct_from(system_id),
        )
    )
    # One statement gives both sets one MVCC snapshot; ORM visibility criteria apply to both endpoints.
    return select(outgoing.scalar_subquery() + incoming.scalar_subquery())


def read_relationship_count(system_id: int, db: Session) -> SourceRelationshipCountRead:
    # Read access and endpoint visibility are identical to source detail, including historical eligible Assets.
    get_source_system(system_id, db)
    # Flush required caller work before the optional SAVEPOINT; business write errors must propagate.
    db.flush()
    try:
        # A count is optional. PostgreSQL cancellation must not poison the surrounding detail transaction.
        with db.begin_nested():
            count = db.scalar(relationship_count_statement(system_id))
        return SourceRelationshipCountRead(count=count, status="available")
    except DBAPIError as error:
        if getattr(error.orig, "sqlstate", None) not in {"57014", "55P03"}:
            raise
        return SourceRelationshipCountRead(count=None, status="unavailable")


def source_inventory(
    system_id: int, db: Session, *, include_relationship_count: bool
) -> tuple[TechnicalAssetCounts, int, int | None]:
    # Count eligible source members by their numeric type before resolving the small set of public type codes.
    # Visibility remains inside the aggregate; historical states and custom types retain the same exact total.
    typed_counts = (
        select(Asset.asset_type_id, func.count(Asset.id).label("asset_count"))
        .where(Asset.source_system_id == system_id)
        .group_by(Asset.asset_type_id)
        .subquery()
    )
    counts = dict(
        db.execute(
            select(AssetType.code, typed_counts.c.asset_count).join(
                typed_counts, typed_counts.c.asset_type_id == AssetType.id
            )
        ).all()
    )
    relationships = (
        read_relationship_count(system_id, db) if include_relationship_count else None
    )
    asset_counts = TechnicalAssetCounts.model_validate(
        {
            code: counts.get(code, 0)
            for code in (
                "catalog",
                "database",
                "schema",
                "table",
                "view",
                "column",
                "collection",
                "field",
                "volume",
                "directory",
                "file",
            )
        }
    )
    return (
        asset_counts,
        sum(counts.values()),
        relationships.count if relationships else None,
    )


def read_source_system_detail(
    system_id: int, db: Session, *, include_relationship_count: bool = True
) -> SourceSystemDetailRead:
    system = get_source_system(system_id, db)
    counts, asset_count, relationship_count = source_inventory(
        system_id, db, include_relationship_count=include_relationship_count
    )
    # Only select safe status columns, not credential ciphertext or connection fields.
    connection = db.execute(
        select(
            SourceSystemConnection.encrypted_password.is_not(None).label("credentials"),
            SourceSystemConnection.last_connection_test_status,
            SourceSystemConnection.last_connection_test_at,
        ).where(SourceSystemConnection.source_system_id == system_id)
    ).one_or_none()
    latest = db.scalar(
        select(SourceSystemSyncRun)
        .where(
            SourceSystemSyncRun.source_system_id == system_id,
        )
        .order_by(SourceSystemSyncRun.created_at.desc(), SourceSystemSyncRun.id.desc())
        .limit(1)
    )
    # Queue history and currently active work are separate: cancelling the newest request cannot hide its predecessor.
    active = db.scalar(
        select(SourceSystemSyncRun)
        .where(
            SourceSystemSyncRun.source_system_id == system_id,
            SourceSystemSyncRun.status.in_(("queued", "running")),
        )
        .order_by(SourceSystemSyncRun.id)
        .limit(1)
    )
    last_success = db.scalar(
        select(func.max(SourceSystemSyncRun.completed_at)).where(
            SourceSystemSyncRun.source_system_id == system_id,
            SourceSystemSyncRun.status == "succeeded",
        )
    )
    next_run = db.scalar(
        select(SourceSystemSyncSchedule.next_run_at).where(
            SourceSystemSyncSchedule.source_system_id == system_id,
            SourceSystemSyncSchedule.is_enabled.is_(True),
        )
    )
    health = (
        "not_configured"
        if connection is None
        else connection.last_connection_test_status
        if connection.last_connection_test_status in {"succeeded", "failed"}
        else "untested"
    )
    return SourceSystemDetailRead(
        connector_configuration=create_default_registry().configuration(
            system.source_type
        ),
        **_to_read(system, asset_count).model_dump(),
        connection_configured=connection is not None,
        credentials_configured=bool(connection and connection.credentials),
        connection_health=health,
        last_connection_test_at=connection.last_connection_test_at
        if connection
        else None,
        sync_status=latest.status if latest else None,
        latest_sync_run=SourceSystemSyncRunRead.model_validate(latest)
        if latest
        else None,
        active_sync_run=SourceSystemSyncRunRead.model_validate(active)
        if active
        else None,
        last_successful_sync_at=last_success,
        next_scheduled_sync_at=next_run,
        asset_counts=counts,
        relationship_count=relationship_count,
    )


def check_source_code(
    code: str, system_id: int | None, db: Session, current_user: User
) -> SourceSystemCodeAvailability:
    """Administrators check a global identifier without receiving another source's details."""
    if system_id is not None:
        require_source_management(db, current_user, get_source_system(system_id, db))
    elif not source_management_options(db, current_user).can_create:
        raise HTTPException(403, MANAGE_MESSAGE)
    query = select(SourceSystem.id).where(SourceSystem.code == code)
    if system_id is not None:
        # Editing a source keeps its own code available; other sources remain protected.
        query = query.where(SourceSystem.id != system_id)
    return SourceSystemCodeAvailability(
        code=code, available=db.scalar(query.limit(1)) is None
    )


def _host_key(host: str) -> str:
    # DNS names are case-insensitive, and IPv6 addresses have several equivalent representations.
    candidate = host[1:-1] if host.startswith("[") and host.endswith("]") else host
    try:
        return str(ip_address(candidate))
    except ValueError:
        return host.rstrip(".").casefold()


def is_source_host_registered(host: str, db: Session, actor: User) -> bool:
    # Registration can warn across connectors without exposing another source or resolving DNS.
    require_source_creation(db, actor)
    key = _host_key(host)
    registered = db.scalars(
        select(SourceSystemConnection.host)
        .join(SourceSystem, SourceSystem.id == SourceSystemConnection.source_system_id)
        .where(SourceSystem.source_type != MANUAL_SOURCE_TYPE)
        .distinct()
        .execution_options(yield_per=100)
    )
    try:
        return any(_host_key(existing) == key for existing in registered)
    finally:
        registered.close()


def create_source_system(
    data: SourceSystemCreate, db: Session, current_user: User
) -> SourceSystemRead:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    domain_id = creation_domain_id(db, current_user, data.application_domain_id)
    _require_unique(db, data.code, data.name)
    _require_application_owner(data.application_owner_id, db)
    _require_data_domain(data.data_domain_id, db, current_user)
    _require_application_domain(domain_id, db)
    system = SourceSystem(**{**data.model_dump(), "application_domain_id": domain_id})
    db.add(system)
    _commit(db, system, "Source system could not be saved")
    return _to_read(system, 0)


def _require_application_domain(domain_id: int | None, db: Session) -> None:
    # Missing application context is valid; assigned context must identify an existing domain.
    if domain_id is not None and db.get(ApplicationDomain, domain_id) is None:
        raise HTTPException(
            422, "Application domain must be an existing application domain"
        )


def _require_data_domain(
    domain_id: int | None, db: Session, actor: User | None = None
) -> None:
    # Enterprise sharing is valid; domain-specific capabilities must refer to a real data domain.
    if domain_id is not None and db.get(Domain, domain_id) is None:
        raise HTTPException(422, "Data domain must be an existing data domain")
    # Changing the platform default must not bypass domain authority enforced on mapping rules.
    if (
        actor is not None
        and domain_id is not None
        and not policy.can_manage_catalog_domain(db, actor, domain_id)
    ):
        raise HTTPException(403, "You cannot assign this Data Domain")


def _require_application_owner(owner_id: int | None, db: Session) -> None:
    # Accountability may be unassigned, but cannot refer to an unknown user.
    if owner_id is not None and db.get(User, owner_id) is None:
        raise HTTPException(
            status_code=422, detail="Application owner must be an existing user"
        )


def _require_unique(
    db: Session, code: str | None, name: str | None, system_id: int | None = None
) -> None:
    for column, value, label in (
        (SourceSystem.code, code, "code"),
        (SourceSystem.name, name, "name"),
    ):
        if value is None:
            continue
        statement = select(SourceSystem.id).where(column == value)
        if system_id is not None:
            statement = statement.where(SourceSystem.id != system_id)
        if db.scalar(statement.limit(1)) is not None:
            raise HTTPException(
                status_code=409, detail=f"Source system {label} already exists"
            )


def update_source_system(
    system_id: int,
    data: SourceSystemUpdate,
    db: Session,
    current_user: User,
    *,
    commit: bool = True,
) -> SourceSystemRead:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    # Lock the source before loading its current defaults; publication and workers lock this row too.
    system = db.scalar(
        select(SourceSystem)
        .where(SourceSystem.id == system_id)
        .with_for_update(of=SourceSystem)
        .execution_options(populate_existing=True)
    )
    if system is None:
        raise HTTPException(404, "Source system not found")
    require_source_operation(db, current_user, system)
    values = data.model_dump(exclude_unset=True)
    # Owners may update prose only; even unchanged configuration fields require administrator authority.
    if not policy.is_admin(current_user) and set(values) - {"description"}:
        raise HTTPException(
            403, "Only administrators can change source system configuration"
        )
    domain_changed = (
        "data_domain_id" in values and values["data_domain_id"] != system.data_domain_id
    )
    _reject_nulls(values, NON_NULLABLE_FIELDS)
    if "application_owner_id" in values:
        _require_application_owner(data.application_owner_id, db)
    if "application_domain_id" in values:
        require_destination_domain(db, current_user, data.application_domain_id)
        _require_application_domain(data.application_domain_id, db)
    if "data_domain_id" in values:
        _require_data_domain(data.data_domain_id, db, current_user)
    asset_count = _count_assets(system.id, db)
    changed_frozen = [
        field
        for field in FROZEN_WHEN_IN_USE
        if field in values and values[field] != getattr(system, field)
    ]
    # Preserve connector settings and scan schedules when users edit a registered source.
    if (
        "source_type" in changed_frozen
        and data.source_type == MANUAL_SOURCE_TYPE
        and (system.connection is not None or system.sync_schedule is not None)
    ):
        raise HTTPException(
            409,
            "A source system with connection or schedule settings cannot become Manual",
        )
    # Hidden Assets still freeze their physical source identity while public counts show eligible Assets only.
    retained_count = (
        _count_assets(system.id, db, include_excluded=True)
        if changed_frozen
        else asset_count
    )
    if changed_frozen and not retained_count:
        from app.source_systems.scan_model import (
            DiscoveredContainer,
            ScanDomainRule,
            ScanScopeRule,
        )

        # Queued/running jobs and recorded container identities also depend on the platform code and type.
        if db.scalar(
            select(SourceSystemSyncRun.id)
            .where(
                SourceSystemSyncRun.source_system_id == system.id,
                SourceSystemSyncRun.status.in_(("queued", "running")),
            )
            .limit(1)
        ):
            raise HTTPException(
                409, "Source identity cannot change while source jobs are active"
            )
        inventory_reference = db.scalar(
            select(DiscoveredContainer.id)
            .where(DiscoveredContainer.source_system_id == system.id)
            .limit(1)
        )
        scope_reference = db.scalar(
            select(ScanScopeRule.id)
            .where(
                ScanScopeRule.source_system_id == system.id,
                ScanScopeRule.parent_identity.is_not(None),
            )
            .limit(1)
        )
        domain_reference = db.scalar(
            select(ScanDomainRule.id)
            .where(
                ScanDomainRule.source_system_id == system.id,
                ScanDomainRule.parent_identity.is_not(None),
            )
            .limit(1)
        )
        references = bool(inventory_reference or scope_reference or domain_reference)
    else:
        references = False
    if changed_frozen and (retained_count or references):
        raise HTTPException(
            status_code=409,
            detail=(
                f"{' and '.join(changed_frozen)} cannot change "
                "while assets or discovery configuration reference this source system"
            ),
        )
    _require_unique(
        db,
        values.get("code") if values.get("code") != system.code else None,
        values.get("name") if values.get("name") != system.name else None,
        system.id,
    )
    if domain_changed:
        domains = set(
            db.scalars(
                select(Asset.effective_domain_id)
                .where(Asset.source_system_id == system.id)
                .execution_options(include_excluded_assets=True)
            )
        )
        domains.update([system.data_domain_id, data.data_domain_id])
        require_contribution(
            db,
            current_user,
            authorized=True,
            action=CA.EDIT,
            scopes=[ContributionScope(CS.DATA_ASSET, identity) for identity in domains],
        )
    for field, value in values.items():
        setattr(system, field, value)
    if domain_changed:
        if db.scalar(
            select(SourceSystemSyncRun.id).where(
                SourceSystemSyncRun.source_system_id == system.id,
                SourceSystemSyncRun.status.in_(("queued", "running")),
            )
        ):
            raise HTTPException(
                409, "Finish active source jobs before changing its Data Domain"
            )
    if commit:
        if domain_changed:
            from app.source_systems.execution_lock import source_execution_lock

            with source_execution_lock(db, system.id):
                apply_source_default_assignments(db, system)
                finalize_history_unit(db)
                _commit(db, system, "Source system could not be saved")
        else:
            finalize_history_unit(db)
            _commit(db, system, "Source system could not be saved")
    else:
        # The setup coordinator owns the single commit for cancellation and all settings.
        db.flush()
    return _to_read(system, asset_count)


def apply_source_default_assignments(db: Session, source: SourceSystem) -> None:
    # Run only at the root's final Asset-write boundary, after composed setup settings succeed.
    from app.source_systems.scan_evaluator import evaluate
    from app.source_systems.scan_model import ScanPolicy
    from app.source_systems.scan_service import (
        assignment_windows,
        chain_for_name,
        policy_settings,
        resolve_asset,
    )

    record = (
        db.get(ScanPolicy, source.active_scan_policy_id)
        if source.active_scan_policy_id
        else None
    )
    evaluation = policy_settings(db, record, source=source)
    for assets in assignment_windows(db, source.id):
        stage_existing_many(db, assets)
        for asset in assets:
            resolve_asset(
                asset,
                evaluate(
                    evaluation,
                    chain_for_name(
                        source, asset.external_qualified_name, asset.asset_type.code
                    ),
                    source.data_domain_id,
                ),
                record.id if record else None,
            )
        db.flush()
        finalize_history_unit(
            db, asset_ids=[asset.id for asset in assets], seal_source_id=source.id
        )


def deactivate_source_system(
    system_id: int, db: Session, current_user: User
) -> SourceSystemRead:
    """Deactivate only; assets keep their provenance and are never deleted."""
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    system = get_source_system(system_id, db)
    require_source_management(db, current_user, system)
    system.is_active = False
    _commit(db, system, "Source system could not be saved")
    return _to_read(system, _count_assets(system.id, db))


def source_management_options(
    db: Session, actor: User
) -> SourceSystemManagementOptions:
    # Return live, canonical domain choices so the editor never infers management rights from platform roles.
    admin = policy.is_admin(actor)
    domains = None if admin else owner_domain_ids(db, actor)
    statement = select(ApplicationDomain).order_by(
        ApplicationDomain.name, ApplicationDomain.id
    )
    if domains is not None:
        statement = statement.where(ApplicationDomain.id.in_(domains))
    choices = [
        ApplicationDomainReference.model_validate(domain)
        for domain in db.scalars(statement).all()
    ]
    return SourceSystemManagementOptions(
        can_create=admin,
        allow_no_application_domain=admin,
        application_domains=choices,
    )
