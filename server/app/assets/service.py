from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from fastapi import HTTPException
from sqlalchemy import func, or_, select, text, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, lazyload
from sqlalchemy.sql.elements import ColumnElement

from app.assets.access import require_asset_management, require_source_asset_management
from app.assets.attribute_values import make_rows, normalize_value
from app.assets.history_service import finalize_history_unit, lock_asset, stage_existing
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetOrigin,
    AssetStatus,
    AssetType,
)
from app.assets.schemas import (
    AssetBusinessMetadataRead,
    AssetBusinessMetadataUpdate,
    AssetCreate,
    AssetEditOwner,
    AssetEditRead,
    AssetEditReference,
    AssetEditTypeReference,
    AssetPageResponse,
    AssetRead,
    AssetTypeCreate,
    AssetTypeListItem,
    AssetTypePageResponse,
    AssetTypeRead,
    AssetTypeUpdate,
    AssetUpdate,
)
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
    require_resource_contribution,
)
from app.authorization.policy import can_read_user_account
from app.authorization.principal import Principal
from app.source_systems.model import MANUAL_SOURCE_TYPE, SourceSystem
from app.tags.assignment_repository import delete_for_entities
from app.tags.entity_types import TagEntityType
from app.tags.filtering import TagFilter, tag_predicate
from app.users.model import User

ASSET_TYPE_MANAGER_ROLES = {"admin"}
ASSET_MANAGER_ROLES = {"admin"}
IDENTITY_FIELDS = ("source_system_id", "external_id", "external_qualified_name")
NON_NULLABLE_ASSET_FIELDS = {"asset_type_id", "name", "status"}
NON_NULLABLE_ASSET_TYPE_FIELDS = {"name", "is_active", "sort_order"}


def _require_role(user: User, roles: set[str], message: str) -> None:
    policy.require_platform_role(user, roles, message)


def _reject_nulls(values: dict[str, Any], fields: set[str]) -> None:
    invalid = sorted(name for name in fields if name in values and values[name] is None)
    if invalid:
        raise HTTPException(
            status_code=422, detail=f"{', '.join(invalid)} cannot be null"
        )


def _commit(db: Session, record: Any, conflict_message: str) -> Any:
    try:
        finalize_history_unit(db)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=conflict_message) from None
    db.refresh(record)
    return record


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


# Asset types


def list_asset_types(
    db: Session,
    *,
    include_inactive: bool,
    search: str = "",
    active: bool | None = None,
    system_default: bool | None = None,
    sort_by: Literal[
        "name", "code", "asset_count", "is_active", "is_system_default", "sort_order"
    ] = "sort_order",
    sort_direction: Literal["asc", "desc"] = "asc",
    offset: int,
    limit: int,
) -> AssetTypePageResponse:
    conditions = []
    term = search.strip()
    if term:
        conditions.append(
            or_(
                AssetType.name.contains(term, autoescape=True),
                AssetType.code.contains(term, autoescape=True),
                AssetType.description.contains(term, autoescape=True),
            )
        )
    if active is not None:
        conditions.append(AssetType.is_active.is_(active))
    elif not include_inactive:
        conditions.append(AssetType.is_active.is_(True))
    if system_default is not None:
        conditions.append(AssetType.is_system_default.is_(system_default))

    count_subquery = (
        select(Asset.asset_type_id, func.count(Asset.id).label("asset_count"))
        .group_by(Asset.asset_type_id)
        .subquery()
    )
    total = (
        db.scalar(select(func.count()).select_from(AssetType).where(*conditions)) or 0
    )
    sort_columns = {
        "name": AssetType.name,
        "code": AssetType.code,
        "asset_count": func.coalesce(count_subquery.c.asset_count, 0),
        "is_active": AssetType.is_active,
        "is_system_default": AssetType.is_system_default,
        "sort_order": AssetType.sort_order,
    }
    primary_sort = sort_columns[sort_by]
    primary_sort = (
        primary_sort.desc() if sort_direction == "desc" else primary_sort.asc()
    )
    rows = db.execute(
        select(AssetType, func.coalesce(count_subquery.c.asset_count, 0))
        .outerjoin(count_subquery, count_subquery.c.asset_type_id == AssetType.id)
        .where(*conditions)
        .order_by(primary_sort, AssetType.name, AssetType.id)
        .offset(offset)
        .limit(limit)
    ).all()
    items = [
        AssetTypeListItem(
            **AssetTypeRead.model_validate(asset_type).model_dump(),
            asset_count=int(asset_count),
        )
        for asset_type, asset_count in rows
    ]
    return AssetTypePageResponse(items=items, total=total)


def read_asset_type(asset_type_id: int, db: Session) -> AssetType:
    asset_type = db.get(AssetType, asset_type_id)
    if asset_type is None:
        raise HTTPException(status_code=404, detail="Asset type not found")
    return asset_type


def create_asset_type(
    data: AssetTypeCreate, db: Session, current_user: User
) -> AssetType:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    _require_role(
        current_user, ASSET_TYPE_MANAGER_ROLES, "You cannot manage asset types"
    )
    if db.scalar(select(AssetType.id).where(AssetType.code == data.code)):
        raise HTTPException(status_code=409, detail="Asset type code already exists")
    asset_type = AssetType(**data.model_dump())
    db.add(asset_type)
    return _commit(db, asset_type, "Asset type could not be saved")


def update_asset_type(
    asset_type_id: int, data: AssetTypeUpdate, db: Session, current_user: User
) -> AssetType:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    _require_role(
        current_user, ASSET_TYPE_MANAGER_ROLES, "You cannot manage asset types"
    )
    asset_type = read_asset_type(asset_type_id, db)
    values = data.model_dump(exclude_unset=True)
    _reject_nulls(values, NON_NULLABLE_ASSET_TYPE_FIELDS)
    if asset_type.is_system_default and values.get("is_active") is False:
        raise HTTPException(
            status_code=409, detail="System default asset types cannot be deactivated"
        )
    for field, value in values.items():
        setattr(asset_type, field, value)
    return _commit(db, asset_type, "Asset type could not be saved")


def deactivate_asset_type(
    asset_type_id: int, db: Session, current_user: User
) -> AssetType:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    _require_role(
        current_user, ASSET_TYPE_MANAGER_ROLES, "You cannot manage asset types"
    )
    asset_type = read_asset_type(asset_type_id, db)
    if asset_type.is_system_default:
        raise HTTPException(
            status_code=409, detail="System default asset types cannot be deactivated"
        )
    asset_type.is_active = False
    return _commit(db, asset_type, "Asset type could not be saved")


# Assets


@contextmanager
def _inventory_search_memory(db: Session) -> Iterator[None]:
    # Million-Asset substring bitmaps become lossy at PostgreSQL's 4 MiB default.
    # Bound this read to 16 MiB per executor node without lowering an operator's larger setting.
    # A connection savepoint avoids flushing caller ORM work and restores settings even on SQL failure.
    connection = db.connection()
    with connection.begin_nested():
        previous, size = connection.execute(
            text(
                "SELECT current_setting('work_mem'),pg_size_bytes(current_setting('work_mem'))"
            )
        ).one()
        changed = size < 16 * 1024 * 1024
        if changed:
            connection.execute(text("SET LOCAL work_mem='16MB'"))
        yield
        if changed:
            connection.execute(
                text("SELECT set_config('work_mem',:previous,true)"),
                {"previous": previous},
            )


if TYPE_CHECKING:
    from app.source_systems.schemas import SourceTypeOption


def list_asset_source_types(db: Session) -> list["SourceTypeOption"]:
    # Offer connector families only when their sources own browsable Assets, without exposing source details.
    from app.connectors import create_default_registry
    from app.source_systems.schemas import SourceTypeOption

    in_use = set(
        db.scalars(
            select(SourceSystem.source_type)
            .where(
                select(Asset.id)
                .where(Asset.source_system_id == SourceSystem.id)
                .exists()
            )
            .distinct()
        ).all()
    )
    return [
        SourceTypeOption(code=profile.code, name=profile.name)
        for profile in sorted(
            create_default_registry().configurations(),
            key=lambda item: item.name.casefold(),
        )
        if in_use.intersection(profile.source_types)
    ]


def asset_domain_conditions(
    domain_ids: list[int] | None, include_unassigned: bool
) -> list[ColumnElement[bool]]:
    # Asset inventory filters continue to work when the quality experience is off.
    if not domain_ids and not include_unassigned:
        return []
    match = Asset.effective_domain_id.in_(domain_ids or [])
    return [
        or_(match, Asset.effective_domain_id.is_(None)) if include_unassigned else match
    ]


def list_assets(
    db: Session,
    *,
    asset_type_ids: list[int] | None,
    statuses: list[AssetStatus] | None,
    source_system_ids: list[int] | None,
    source_types: list[str] | None = None,
    origins: list[AssetOrigin] | None = None,
    search: str,
    offset: int,
    limit: int,
    tag_filter: TagFilter | None = None,
    data_domain_ids: list[int] | None = None,
    include_unassigned_domains: bool = False,
) -> AssetPageResponse:
    conditions = asset_search_conditions(
        asset_type_ids=asset_type_ids,
        statuses=statuses,
        source_system_ids=source_system_ids,
        source_types=source_types,
        origins=origins,
        search="",
    )
    conditions.extend(
        asset_domain_conditions(data_domain_ids, include_unassigned_domains)
    )
    # Tag matching stays in SQL so asset page totals remain accurate.
    if tag_filter and tag_filter.ids:
        conditions.append(
            tag_predicate(TagEntityType.DATA_ASSET, Asset.id.expression, tag_filter)
        )
    search_term = search.strip()
    if search_term:
        # Prove search membership once, including visibility, instead of repeating wide predicates for count and page.
        # Only identities and ordering keys are materialized; the selected page still receives complete metadata.
        conditions.extend(asset_search_conditions(search=search_term))
        matches = (
            select(Asset.id, Asset.name)
            .where(*conditions)
            .cte("asset_search_matches")
            .prefix_with("MATERIALIZED")
        )
        totals = (
            select(func.count().label("total"))
            .select_from(matches)
            .cte("asset_search_total")
        )
        page = (
            select(matches.c.id, matches.c.name)
            .order_by(matches.c.name, matches.c.id)
            .offset(offset)
            .limit(limit)
            .cte("asset_search_page")
        )
        # The total survives empty and out-of-range pages; hydration and membership share one database snapshot.
        statement = (
            select(Asset, totals.c.total)
            .select_from(totals)
            .outerjoin(page, true())
            .outerjoin(Asset, Asset.id == page.c.id)
            .options(lazyload(Asset.effective_data_domain))
            .order_by(page.c.name, page.c.id)
        )
        with _inventory_search_memory(db):
            rows = db.execute(statement).all()
        return AssetPageResponse(
            items=[
                AssetRead.model_validate(asset)
                for asset, _ in rows
                if asset is not None
            ],
            total=rows[0][1],
        )

    # Creation time is non-null for every Asset. Counting it preserves exact MVCC totals while
    # avoiding optimistic index-only visibility probes after observation-clock updates clear visibility bits.
    # This intentionally trades a modest warm-count cost for a predictable heap aggregate; no cache or estimate is used.
    total = db.scalar(select(func.count(Asset.created_at)).where(*conditions)) or 0
    page_ids = (
        select(Asset.id)
        .where(*conditions)
        .order_by(Asset.name, Asset.id)
        .offset(offset)
        .limit(limit)
        .subquery()
    )
    # Stored Domain IDs satisfy AssetRead; unrelated Domain enrichment remains available to other callers.
    items = db.scalars(
        select(Asset)
        .options(lazyload(Asset.effective_data_domain))
        .join(page_ids, page_ids.c.id == Asset.id)
        .order_by(Asset.name, Asset.id)
    ).all()
    return AssetPageResponse(
        items=[AssetRead.model_validate(item) for item in items], total=total
    )


def asset_search_conditions(
    *,
    asset_type_ids: list[int] | None = None,
    statuses: list[AssetStatus] | None = None,
    source_system_ids: list[int] | None = None,
    source_types: list[str] | None = None,
    origins: list[AssetOrigin] | None = None,
    search: str = "",
) -> list[ColumnElement[bool]]:
    conditions = []
    if asset_type_ids:
        conditions.append(Asset.asset_type_id.in_(asset_type_ids))
    if statuses:
        conditions.append(Asset.status.in_(statuses))
    if source_system_ids:
        conditions.append(Asset.source_system_id.in_(source_system_ids))
    if source_types:
        # Registered aliases represent one supported connector family, including historical Unity source codes.
        from app.connectors import create_default_registry

        registry = create_default_registry()
        codes: set[str] = set()
        for code in source_types:
            profile = registry.configuration(code)
            codes.update(profile.source_types if profile is not None else [code])
        conditions.append(
            Asset.source_system_id.in_(
                select(SourceSystem.id).where(SourceSystem.source_type.in_(codes))
            )
        )
    if origins:
        conditions.append(Asset.origin.in_(origins))
    search_term = search.strip()
    if search_term:
        conditions.append(
            or_(
                Asset.name.contains(search_term, autoescape=True),
                Asset.display_name.contains(search_term, autoescape=True),
                Asset.description.contains(search_term, autoescape=True),
                Asset.external_qualified_name.contains(search_term, autoescape=True),
            )
        )
    return conditions


def read_asset(asset_id: int, db: Session, *, lock: bool = False) -> Asset:
    # Existing references remain readable outside scan scope; writers still lock retained accountability.
    asset = (
        lock_asset(db, asset_id)
        if lock
        else db.get(
            Asset, asset_id, execution_options={"include_excluded_assets": True}
        )
    )
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found")
    return asset


def _asset_edit_owner(user: User | None, actor: User) -> AssetEditOwner | None:
    if user is None:
        return None
    return AssetEditOwner(
        id=user.id,
        display_name=" ".join(
            part for part in (user.firstname.strip(), user.lastname.strip()) if part
        ),
        email=user.email if can_read_user_account(actor, user.id) else "",
    )


def read_asset_for_edit(
    asset_id: int, db: Session, current_user: User
) -> AssetEditRead:
    asset = read_asset(asset_id, db)
    owner = (
        db.get(User, asset.data_owner_id) if asset.data_owner_id is not None else None
    )
    return AssetEditRead(
        id=asset.id,
        name=asset.name,
        display_name=asset.display_name,
        external_qualified_name=asset.external_qualified_name,
        asset_type=AssetEditTypeReference(
            id=asset.asset_type.id,
            name=asset.asset_type.name,
            code=asset.asset_type.code,
        ),
        source_system=(
            AssetEditReference(id=asset.source_system.id, name=asset.source_system.name)
            if asset.source_system is not None
            else None
        ),
        status=asset.status,
        description=asset.description,
        owner=_asset_edit_owner(owner, current_user),
        updated_at=asset.updated_at,
    )


def stage_asset_description(
    asset: Asset, description: str | None, db: Session, actor: Principal
) -> bool:
    # Publication shares normal metadata authority and audit history, without an independent commit.
    db.refresh(asset, with_for_update={"of": Asset})
    require_asset_management(db, actor, asset)
    if asset.description == description:
        return False
    require_resource_contribution(db, actor, asset)
    set_audit_actor(db, actor)
    stage_existing(db, asset, change_source="publication")
    asset.description = description
    return True


def update_asset_business_metadata(
    asset_id: int,
    data: AssetBusinessMetadataUpdate,
    db: Session,
    current_user: User,
) -> AssetBusinessMetadataRead:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    asset = read_asset(asset_id, db, lock=True)
    require_asset_management(db, current_user, asset)
    require_resource_contribution(db, current_user, asset)
    owner = stage_business_metadata_update(asset, data, db)
    saved = _commit(db, asset, "Asset could not be saved")
    return AssetBusinessMetadataRead(
        id=saved.id,
        description=saved.description,
        owner=_asset_edit_owner(owner, current_user),
        updated_at=saved.updated_at,
    )


def stage_business_metadata_update(
    asset: Asset, data: AssetBusinessMetadataUpdate, db: Session
) -> User | None:
    # Authorized callers supply a locked Asset; this shared step preserves human ownership and history rules.
    values = data.model_dump(exclude_unset=True)
    owner_id = data.data_owner_id if "data_owner_id" in values else asset.data_owner_id
    owner = db.get(User, owner_id) if owner_id is not None else None
    if owner_id is not None and owner is None:
        db.rollback()
        raise HTTPException(status_code=404, detail="Data owner not found")

    # Capture the previous state before any field changes so both write channels produce the same evidence.
    stage_existing(db, asset)
    if "data_owner_id" in values:
        if owner_id != asset.data_owner_id:
            asset.data_owner_since = _utcnow() if owner_id is not None else None
        asset.data_owner_id = owner_id
    if "description" in values:
        asset.description = data.description
    return owner


def _require_assignable_type(asset_type_id: int, db: Session) -> None:
    asset_type = db.get(AssetType, asset_type_id)
    if asset_type is None or not asset_type.is_active:
        raise HTTPException(
            status_code=422, detail="Asset type must be an existing active asset type"
        )


def _require_assignable_source_system(
    source_system_id: int | None, db: Session
) -> None:
    if source_system_id is None:
        return
    system = db.get(SourceSystem, source_system_id)
    if system is None or not system.is_active:
        raise HTTPException(
            status_code=422,
            detail="Source system must be an existing active source system",
        )


def _require_unique_identity(
    db: Session,
    source_system_id: int | None,
    external_id: str | None,
    external_qualified_name: str | None,
    asset_id: int | None = None,
) -> None:
    """Reject a second Asset with the same identity within one source system.

    Identity is `external_id`; only Assets without one are identified by their
    qualified name (mirrors the database unique keys).
    """
    if source_system_id is None:
        return
    if external_id is not None:
        condition = Asset.external_id == external_id
        message = "An asset with this source system and external ID already exists"
    elif external_qualified_name is not None:
        condition = (Asset.external_qualified_name == external_qualified_name) & (
            Asset.external_id.is_(None)
        )
        message = "An asset with this source system and qualified name already exists"
    else:
        return
    statement = select(Asset.id).where(
        Asset.source_system_id == source_system_id, condition
    )
    if asset_id is not None:
        statement = statement.where(Asset.id != asset_id)
    # Retained excluded Assets still own their source identities and must produce a deliberate conflict.
    if (
        db.scalar(statement.limit(1).execution_options(include_excluded_assets=True))
        is not None
    ):
        raise HTTPException(status_code=409, detail=message)


def create_asset(data: AssetCreate, db: Session, current_user: User) -> Asset:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    require_source_asset_management(db, current_user, data.source_system_id)
    asset = _stage_asset(data, db, current_user)
    return _commit(db, asset, "Asset could not be saved")


def stage_lineage_asset(data: AssetCreate, db: Session, current_user: User) -> Asset:
    # Custodians can create technical metadata only under sources in their actual domain scope.
    from app.assets.lineage_access import writable_source_ids

    allowed = writable_source_ids(db, current_user)
    if data.source_system_id is None or (
        allowed is not None and data.source_system_id not in allowed
    ):
        raise HTTPException(403, "You cannot create assets for this source system")
    require_source_asset_management(db, current_user, data.source_system_id)
    set_audit_actor(db, current_user)
    return _stage_asset(data, db, current_user)


def _stage_asset(data: AssetCreate, db: Session, actor: User) -> Asset:
    source = (
        db.get(
            SourceSystem,
            data.source_system_id,
            with_for_update={"of": SourceSystem},
            populate_existing=True,
        )
        if data.source_system_id
        else None
    )
    require_source_asset_management(db, actor, data.source_system_id)
    _require_assignable_source_system(data.source_system_id, db)
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.CREATE,
        scopes=[
            ContributionScope(CS.DATA_ASSET, source.data_domain_id if source else None)
        ],
    )
    if source is not None and source.source_type == MANUAL_SOURCE_TYPE:
        raise HTTPException(
            422, "Use the Manual Asset API to register Assets in this source"
        )
    return _stage_asset_record(data, db)


def _stage_asset_record(data: AssetCreate, db: Session) -> Asset:
    # Both creation paths share Asset identity validation and catalogue attribute defaults.
    _require_assignable_type(data.asset_type_id, db)
    _require_assignable_source_system(data.source_system_id, db)
    _require_data_owner(data.data_owner_id, db)
    _require_unique_identity(
        db, data.source_system_id, data.external_id, data.external_qualified_name
    )
    values = data.model_dump()
    asset = Asset(
        **values,
        origin="manual",
        data_owner_since=_utcnow() if data.data_owner_id is not None else None,
        metadata_updated_at=_utcnow() if data.metadata_json is not None else None,
    )
    db.add(asset)
    for attribute_type in db.scalars(
        select(AssetAttributeType).where(
            AssetAttributeType.asset_type_id == data.asset_type_id,
            AssetAttributeType.is_active.is_(True),
            AssetAttributeType.default_value.is_not(None),
        )
    ).all():
        # Defaults were validated when the definition was saved.
        defaults = normalize_value(
            attribute_type.data_type,
            attribute_type.is_multi_value,
            attribute_type.default_value,
        )
        for row in make_rows(
            attribute_type.id,
            attribute_type.asset_type_id,
            attribute_type.data_type,
            defaults,
        ):
            row.asset = asset
            db.add(row)
    return asset


def is_managed_manual_asset(asset: Asset, source: SourceSystem | None = None) -> bool:
    # Legacy records without a canonical locator continue through ordinary Asset workflows.
    locator = asset.external_qualified_name or ""
    if asset.external_id is not None or not locator.startswith("manual://"):
        return False
    source = source if source is not None else asset.source_system
    return (
        source is not None
        and source.source_type == MANUAL_SOURCE_TYPE
        and locator.startswith(f"manual://{source.code}/")
    )


def update_asset(
    asset_id: int, data: AssetUpdate, db: Session, current_user: User
) -> Asset:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    asset = lock_asset(db, asset_id, destination_source_id=data.source_system_id)
    require_asset_management(db, current_user, asset)
    require_resource_contribution(db, current_user, asset)
    values = data.model_dump(exclude_unset=True)
    _reject_nulls(values, NON_NULLABLE_ASSET_FIELDS)
    if "data_owner_id" in values:
        _require_data_owner(values["data_owner_id"], db)
        if values["data_owner_id"] != asset.data_owner_id:
            values["data_owner_since"] = (
                _utcnow() if values["data_owner_id"] is not None else None
            )
    new_type_id = values.get("asset_type_id")
    if new_type_id is not None and new_type_id != asset.asset_type_id:
        _require_assignable_type(new_type_id, db)
        if db.scalar(
            select(AssetAttributeValue.id)
            .where(AssetAttributeValue.asset_id == asset.id)
            .limit(1)
        ):
            raise HTTPException(
                status_code=409,
                detail="Asset type cannot change while the asset has attribute values",
            )
    if asset.origin == "discovered":
        changed = [
            field
            for field in IDENTITY_FIELDS
            if field in values and values[field] != getattr(asset, field)
        ]
        if changed:
            raise HTTPException(
                status_code=409,
                detail="The source identity of a discovered asset cannot be changed",
            )
    new_source_id = values.get("source_system_id", asset.source_system_id)
    # Manual locators and lifecycle must change through the versioned maintenance contract.
    destination_source = db.get(SourceSystem, new_source_id) if new_source_id else None
    if (
        is_managed_manual_asset(asset)
        and any(
            field in values and values[field] != getattr(asset, field)
            for field in (
                *IDENTITY_FIELDS,
                "name",
                "asset_type_id",
                "status",
                "metadata_json",
            )
        )
    ) or (
        destination_source is not None
        and destination_source.source_type == MANUAL_SOURCE_TYPE
        and (
            new_source_id != asset.source_system_id
            or (
                "external_qualified_name" in values
                and (values["external_qualified_name"] or "").startswith("manual://")
            )
        )
    ):
        raise HTTPException(422, "Use the Manual Asset API for this change")
    if new_source_id != asset.source_system_id:
        require_source_asset_management(db, current_user, new_source_id)
        _require_assignable_source_system(new_source_id, db)
    _require_unique_identity(
        db,
        new_source_id,
        values.get("external_id", asset.external_id),
        values.get("external_qualified_name", asset.external_qualified_name),
        asset.id,
    )
    source = (
        db.get(
            SourceSystem,
            new_source_id,
            with_for_update={"of": SourceSystem},
            populate_existing=True,
        )
        if new_source_id
        else None
    )
    destination = asset.data_domain_id or (
        source.data_domain_id
        if source
        and asset.assignment_mode == "inherited"
        and asset.assignment_resolved_at is None
        else asset.effective_data_domain_id
    )
    require_resource_contribution(
        db,
        current_user,
        asset,
        destination=ContributionScope(CS.DATA_ASSET, destination),
    )
    stage_existing(db, asset)
    if "metadata_json" in values and values["metadata_json"] != asset.metadata_json:
        asset.metadata_updated_at = _utcnow()
    for field, value in values.items():
        setattr(asset, field, value)
    return _commit(db, asset, "Asset could not be saved")


def archive_asset(asset_id: int, db: Session, current_user: User) -> Asset:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    asset = read_asset(asset_id, db, lock=True)
    require_asset_management(db, current_user, asset)
    require_resource_contribution(db, current_user, asset, CA.DELETE)
    # Canonical Manual Assets reserve their names and keep all links when archived.
    if is_managed_manual_asset(asset):
        raise HTTPException(422, "Use the Manual Asset API to archive this Asset")
    stage_existing(db, asset)
    # The existing DELETE archives the Asset; remove its Tag links in that same transaction.
    delete_for_entities(db, "data_asset", [asset.id])
    asset.status = "archived"
    return _commit(db, asset, "Asset could not be saved")


def _require_data_owner(owner_id: int | None, db: Session) -> None:
    """Only existing Users can be accountable for a technical Asset."""
    if owner_id is not None and db.get(User, owner_id) is None:
        raise HTTPException(
            status_code=422, detail="Data owner must be an existing user"
        )
