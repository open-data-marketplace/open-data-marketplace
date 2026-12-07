"""Maintain the physical catalogue of one Manual Source system."""

from collections.abc import Mapping
from typing import cast
from urllib.parse import quote, unquote

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.access import require_asset_management, require_source_asset_management
from app.assets.history_service import stage_existing
from app.assets.manual_schemas import (
    ManualAssetCreate,
    ManualAssetPage,
    ManualAssetRead,
    ManualAssetRelocate,
    ManualAssetTarget,
    ManualAssetUpdate,
    ManualKind,
)
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.assets.relationship_service import validate_relationship
from app.assets.schemas import AssetCreate
from app.assets.service import (
    _commit,
    _stage_asset_record,
    _utcnow,
    is_managed_manual_asset,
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
from app.authorization.principal import ApplicationPrincipal
from app.external_applications.service import current_application, get_application
from app.source_systems.model import MANUAL_SOURCE_TYPE, SourceSystem
from app.users.model import User

type Actor = User | ApplicationPrincipal
KINDS = ("table", "view", "column")
COLUMN_FIELDS = ("data_type", "nullable", "ordinal_position")


def _grant(source_id: int) -> str:
    # Source IDs keep a grant tied to the same registration when its code changes.
    return f"manual_asset_maintenance:{source_id}"


def read_grant(db: Session, admin: User, application_id: int, source_code: str) -> bool:
    # Administrators can inspect explicit grants independently of current domain eligibility.
    policy.require_admin(admin)
    source = _source(db, source_code, lock=False)
    application = get_application(db, admin, application_id)
    return _grant(source.id) in application.permissions


def set_grant(
    db: Session, admin: User, application_id: int, source_code: str, enabled: bool
) -> None:
    # Follow the same source-first lock order as maintenance requests.
    policy.require_admin(admin)
    source = _source(db, source_code, lock=True)
    application = get_application(db, admin, application_id, lock=True)
    if enabled and (
        source.data_domain_id is None or application.domain_id != source.data_domain_id
    ):
        raise HTTPException(
            422, "The Application and Manual source must share a Data Domain"
        )
    set_audit_actor(db, admin)
    permissions = set(application.permissions)
    if enabled:
        permissions.add(_grant(source.id))
    else:
        permissions.discard(_grant(source.id))
    application.permissions = sorted(permissions)
    db.commit()


def _source(db: Session, code: str, *, lock: bool) -> SourceSystem:
    # Protect name, hierarchy and authorization checks with the existing source-first lock.
    statement = select(SourceSystem).where(
        SourceSystem.code == code, SourceSystem.source_type == MANUAL_SOURCE_TYPE
    )
    if lock:
        statement = statement.with_for_update(of=SourceSystem).execution_options(
            populate_existing=True
        )
    source = db.scalar(statement)
    if source is None:
        raise HTTPException(404, "Manual source system not found")
    return source


def _scope(db: Session, actor: Actor, code: str, *, write: bool) -> SourceSystem:
    # Require live credentials and both source-specific and Data Domain authority.
    source = _source(db, code, lock=write)
    if isinstance(actor, ApplicationPrincipal):
        current_application(
            db,
            actor.application_id,
            actor.credential_id,
            actor.domain_id,
            {_grant(source.id)},
            lock=write,
        )
        if actor.domain_id != source.data_domain_id:
            raise HTTPException(
                403, "Manual source is outside the Application's Data Domain"
            )
    elif write:
        require_source_asset_management(db, actor, source.id)
    if write:
        if not source.is_active:
            raise HTTPException(409, "Manual source system is inactive")
        set_audit_actor(db, actor)
    return source


def _locator(source: SourceSystem, name: str, *, column: bool) -> tuple[str, str]:
    # The schema marker keeps qualified paths distinct from unqualified Column paths.
    prefix = f"{source.code}::manual://{source.code}/"
    if not name.startswith(prefix):
        raise HTTPException(
            422, "Global asset name must identify the selected Manual source"
        )
    parts = name[len(prefix) :].split("/")
    depth = 2 if column else 1
    if len(parts) != depth and not (len(parts) == depth + 2 and parts[0] == "schema"):
        raise HTTPException(422, "Invalid Manual asset path")
    try:
        decoded = [unquote(part, errors="strict") for part in parts]
    except UnicodeError:
        raise HTTPException(422, "Invalid UTF-8 in Manual asset path") from None
    if (
        any(
            not value.strip()
            or value in (".", "..")
            or len(value) > 255
            or any(ord(char) < 32 or ord(char) == 127 for char in value)
            or quote(value, safe="") != part
            for part, value in zip(parts, decoded, strict=True)
        )
        or len(name.split("::", 1)[1]) > 700
    ):
        raise HTTPException(
            422, "Manual asset path must use canonical percent encoding"
        )
    return name.split("::", 1)[1], decoded[-1]


def _reserve_locator(
    db: Session, source: SourceSystem, locator: str, asset_id: int | None = None
) -> None:
    # Existing manually catalogued records can already claim a name even with an external ID.
    statement = (
        select(Asset.id)
        .where(
            Asset.source_system_id == source.id,
            Asset.external_qualified_name == locator,
        )
        .execution_options(include_excluded_assets=True)
    )
    if asset_id is not None:
        statement = statement.where(Asset.id != asset_id)
    with db.no_autoflush:
        if db.scalar(statement.limit(1)) is not None:
            raise HTTPException(409, "Manual Asset name already exists")


def _managed(source: SourceSystem):
    # Existing generic Assets without a canonical Manual identity remain in the ordinary catalogue.
    return (
        Asset.source_system_id == source.id,
        Asset.external_id.is_(None),
        Asset.external_qualified_name.startswith(
            f"manual://{source.code}/", autoescape=True
        ),
        Asset.asset_type.has(AssetType.code.in_(KINDS)),
    )


def _asset(db: Session, source: SourceSystem, name: str, *, lock: bool) -> Asset:
    # Look up the exact locator, including archived records which reserve their names.
    qualified = name.removeprefix(f"{source.code}::")
    if qualified == name:
        raise HTTPException(
            422, "Global asset name must identify the selected Manual source"
        )
    statement = select(Asset).where(
        *_managed(source), Asset.external_qualified_name == qualified
    )
    if lock:
        statement = statement.with_for_update(of=Asset).execution_options(
            populate_existing=True
        )
    asset = db.scalar(statement)
    if asset is None:
        raise HTTPException(404, "Manual Asset not found")
    return asset


def _authorize(db: Session, actor: Actor, asset: Asset, action: CA | None) -> None:
    # An explicitly reassigned Asset is outside the Application's write and read scope.
    if isinstance(actor, ApplicationPrincipal):
        if asset.effective_domain_id != actor.domain_id:
            raise HTTPException(404, "Manual Asset not found")
    elif action is not None:
        require_asset_management(db, actor, asset)
    if action is not None:
        require_resource_contribution(db, actor, asset, action)


def _parent(
    db: Session,
    actor: Actor,
    source: SourceSystem,
    locator: str,
    kind: str,
    parent_name: str | None,
) -> Asset | None:
    # A Column path and its explicit containment edge must describe the same parent.
    if kind != "column":
        if parent_name is not None:
            raise HTTPException(
                422, "Tables and Views belong directly to the Manual source"
            )
        return None
    if (
        parent_name is None
        or parent_name != f"{source.code}::{locator.rsplit('/', 1)[0]}"
    ):
        raise HTTPException(422, "Column path must match its parent_global_asset_name")
    parent = _asset(db, source, parent_name, lock=True)
    _authorize(db, actor, parent, CA.RELATIONSHIPS)
    if parent.asset_type.code not in ("table", "view") or parent.status != "active":
        raise HTTPException(409, "Column parent must be an active Table or View")
    return parent


def _read(source: SourceSystem, asset: Asset) -> ManualAssetRead:
    # Return existing column metadata and a version shared across UI and API writes.
    kind = cast(ManualKind, asset.asset_type.code)
    locator = cast(str, asset.external_qualified_name)
    metadata = asset.metadata_json or {}
    return ManualAssetRead(
        id=asset.id,
        global_asset_name=f"{source.code}::{locator}",
        parent_global_asset_name=(
            f"{source.code}::{locator.rsplit('/', 1)[0]}" if kind == "column" else None
        ),
        asset_type=kind,
        status=asset.status,
        version=asset.updated_at.isoformat(),
        description=asset.description,
        **{field: metadata.get(field) for field in COLUMN_FIELDS},
    )


def read_assets(
    db: Session, actor: Actor, code: str, name: str | None, after_id: int, limit: int
) -> ManualAssetRead | ManualAssetPage:
    # Exact lookup and paginated discovery apply the same effective domain boundary.
    source = _scope(db, actor, code, write=False)
    if name is not None:
        asset = _asset(db, source, name, lock=False)
        _authorize(db, actor, asset, None)
        return _read(source, asset)
    statement = select(Asset).where(*_managed(source), Asset.id > after_id)
    if isinstance(actor, ApplicationPrincipal):
        statement = statement.where(Asset.effective_domain_id == actor.domain_id)
    rows = list(db.scalars(statement.order_by(Asset.id).limit(limit + 1)))
    return ManualAssetPage(
        items=[_read(source, asset) for asset in rows[:limit]],
        next_after_id=rows[limit - 1].id if len(rows) > limit else None,
    )


def _metadata(
    data: ManualAssetCreate | ManualAssetUpdate, kind: str
) -> dict[str, str | bool | int | None]:
    # Explicit null clears a field; omitted fields leave existing metadata untouched.
    values = {
        field: getattr(data, field)
        for field in COLUMN_FIELDS
        if field in data.model_fields_set
    }
    if values and kind != "column":
        raise HTTPException(422, "Column metadata is only valid for Columns")
    return values


def _containment_type(
    db: Session, parent: Asset, column: Asset
) -> AssetRelationshipType:
    # Use the ordinary containment relationship and its configured type constraints.
    statement = select(AssetRelationshipType).where(
        AssetRelationshipType.code == "contains",
        AssetRelationshipType.is_active.is_(True),
    )
    with db.no_autoflush:
        relationship_type = db.scalar(statement)
        if relationship_type is not None:
            validate_relationship(relationship_type, parent, column)
    if relationship_type is None:
        raise HTTPException(409, "Asset containment is unavailable")
    return relationship_type


def create(
    db: Session, actor: Actor, code: str, data: ManualAssetCreate
) -> ManualAssetRead:
    # A duplicate locator, including an archived one, cannot create a second Asset.
    source = _scope(db, actor, code, write=True)
    locator, name = _locator(
        source, data.global_asset_name, column=data.asset_type == "column"
    )
    metadata = {
        key: value
        for key, value in _metadata(data, data.asset_type).items()
        if value is not None
    }
    parent = _parent(
        db, actor, source, locator, data.asset_type, data.parent_global_asset_name
    )
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.CREATE,
        scopes=[ContributionScope(CS.DATA_ASSET, source.data_domain_id)],
    )
    kind = db.scalar(select(AssetType).where(AssetType.code == data.asset_type))
    if kind is None:
        raise HTTPException(422, "Asset type is unavailable")
    _reserve_locator(db, source, locator)
    try:
        asset = stage_manual_asset(
            db, source, kind, locator, name, data.description, metadata, parent
        )
        _commit(db, asset, "Manual Asset name already exists")
    except HTTPException:
        db.rollback()
        raise
    return _read(source, asset)


def stage_manual_asset(
    db: Session,
    source: SourceSystem,
    kind: AssetType,
    locator: str,
    name: str,
    description: str | None,
    metadata: Mapping[str, str | int | bool | None],
    parent: Asset | None,
) -> Asset:
    # Single and workbook creates use the same Asset defaults and containment constraints.
    asset = _stage_asset_record(
        AssetCreate(
            asset_type_id=kind.id,
            name=name,
            description=description,
            source_system_id=source.id,
            external_qualified_name=locator,
            metadata_json=dict(metadata) if metadata else None,
        ),
        db,
    )
    if parent is not None:
        relationship_type = _containment_type(db, parent, asset)
        db.add(
            AssetRelationship(
                relationship_type_id=relationship_type.id,
                source_asset=parent,
                target_asset=asset,
            )
        )
    return asset


def _target(
    db: Session, actor: Actor, code: str, data: ManualAssetTarget, action: CA
) -> tuple[SourceSystem, Asset]:
    # The check runs under the same locks as the ensuing write.
    source = _scope(db, actor, code, write=True)
    asset = _asset(db, source, data.global_asset_name, lock=True)
    _authorize(db, actor, asset, action)
    if data.version != asset.updated_at.isoformat():
        raise HTTPException(409, "Asset version has changed; reload and retry")
    return source, asset


def update(
    db: Session, actor: Actor, code: str, data: ManualAssetUpdate
) -> ManualAssetRead:
    # Preserve curated fields and metadata outside the maintenance contract.
    source, asset = _target(db, actor, code, data, CA.EDIT)
    if asset.status == "archived":
        raise HTTPException(409, "Restore the Asset before editing")
    values = _metadata(data, asset.asset_type.code)
    stage_manual_metadata(
        db, asset, data.model_dump(exclude_unset=True, include={"description"}), values
    )
    return _read(source, _commit(db, asset, "Manual Asset could not be updated"))


def stage_manual_metadata(
    db: Session,
    asset: Asset,
    fields: dict[str, str | None],
    values: dict[str, str | int | bool | None],
) -> None:
    # Merge just the supplied technical fields and preserve unrelated Asset metadata.
    stage_existing(db, asset)
    if "description" in fields:
        asset.description = fields["description"]
    if values:
        metadata = dict(asset.metadata_json or {})
        for key, value in values.items():
            if value is None:
                metadata.pop(key, None)
            else:
                metadata[key] = value
        if metadata != (asset.metadata_json or {}):
            asset.metadata_json = metadata or None
            asset.metadata_updated_at = _utcnow()


def _containment(db: Session, asset: Asset, *, incoming: bool):
    # The same persisted edges drive both the catalogue browser and maintenance.
    endpoint = (
        AssetRelationship.target_asset_id
        if incoming
        else AssetRelationship.source_asset_id
    )
    other = (
        AssetRelationship.source_asset_id
        if incoming
        else AssetRelationship.target_asset_id
    )
    return list(
        db.execute(
            select(AssetRelationship, Asset)
            .join(Asset, Asset.id == other)
            .join(
                AssetRelationshipType,
                AssetRelationshipType.id == AssetRelationship.relationship_type_id,
            )
            .where(endpoint == asset.id, AssetRelationshipType.code == "contains")
            .order_by(Asset.id)
            .with_for_update(of=(AssetRelationship, Asset))
        )
    )


def relocate(
    db: Session, actor: Actor, code: str, data: ManualAssetRelocate
) -> ManualAssetRead:
    # Move or rename through containment so linked records keep their stable IDs.
    source, asset = _target(db, actor, code, data, CA.EDIT)
    if asset.status == "archived":
        raise HTTPException(409, "Restore the Asset before moving or renaming it")
    kind = asset.asset_type.code
    locator, name = _locator(
        source, data.new_global_asset_name, column=kind == "column"
    )
    parent = _parent(db, actor, source, locator, kind, data.parent_global_asset_name)
    _reserve_locator(db, source, locator, asset.id)
    if parent is not None:
        entries = _containment(db, asset, incoming=True)
        if len(entries) != 1:
            raise HTTPException(409, "Column must have exactly one parent")
        edge, old_parent = entries[0]
        if old_parent.id != parent.id:
            _authorize(db, actor, old_parent, CA.RELATIONSHIPS)
            _containment_type(db, parent, asset)
            edge.source_asset_id = parent.id
    else:
        descendants = []
        for _, child in _containment(db, asset, incoming=False):
            _authorize(db, actor, child, CA.EDIT)
            next_name = f"{source.code}::{locator}/{quote(child.name, safe='')}"
            if (
                child.source_system_id != source.id
                or child.asset_type.code != "column"
                or not is_managed_manual_asset(child)
            ):
                raise HTTPException(409, "Invalid Manual Asset containment")
            child_locator, _ = _locator(source, next_name, column=True)
            _reserve_locator(db, source, child_locator, child.id)
            descendants.append((child, child_locator))
        # Validate every destination before staging any descendant changes.
        for child, child_locator in descendants:
            stage_existing(db, child)
            child.external_qualified_name = child_locator
    stage_existing(db, asset)
    asset.external_qualified_name = locator
    asset.name = name
    return _read(source, _commit(db, asset, "Manual Asset name already exists"))


def change_lifecycle(
    db: Session, actor: Actor, code: str, data: ManualAssetTarget, *, restore: bool
) -> ManualAssetRead:
    # Archival keeps names and all governance links. Restore rechecks the live hierarchy.
    source, asset = _target(db, actor, code, data, CA.EDIT if restore else CA.DELETE)
    if restore and asset.status == "archived" and asset.asset_type.code == "column":
        locator = cast(str, asset.external_qualified_name)
        _parent(
            db,
            actor,
            source,
            locator,
            "column",
            f"{source.code}::{locator.rsplit('/', 1)[0]}",
        )
    if (
        not restore
        and asset.asset_type.code != "column"
        and any(
            child.status != "archived"
            for _, child in _containment(db, asset, incoming=False)
        )
    ):
        raise HTTPException(
            409, "Archive the Columns before archiving their Table or View"
        )
    stage_existing(db, asset)
    if not restore or asset.status == "archived":
        asset.status = "active" if restore else "archived"
    return _read(
        source, _commit(db, asset, "Manual Asset lifecycle could not be changed")
    )
