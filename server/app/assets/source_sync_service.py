"""Idempotent building blocks for source synchronization.

A synchronization orchestrator runs, per scope:
resolve the SourceSystem and AssetType -> `upsert_asset_from_source` ->
`upsert_asset_attributes` -> `upsert_asset_relationship`, then commit in
batches. Nothing here commits, checks user roles or talks to a source; callers
own the transaction. Assets a source stops reporting are never deleted: after a
*complete, successful* run, `unseen_asset_windows` streams candidates and
`mark_assets_missing` flags them with the existing `missing` status.
"""

from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass
from datetime import datetime

from fastapi import HTTPException
from pydantic import JsonValue
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.assets import attribute_service
from app.assets.history_service import stage_existing, stage_existing_many
from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.assets.relationship_service import (
    _require_duplicate_free,
    _require_linkable,
    validate_relationship,
)
from app.assets.service import _utcnow
from app.assets.source_batch import current_batch, identity_lookup
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_background_contribution,
)
from app.source_systems.model import SourceSystem


class _Unset:
    """Marks a field the source did not report, so curated values survive."""


UNSET = _Unset()


@dataclass(frozen=True)
class UpsertResult:
    asset: Asset
    created: bool
    changed: bool


@dataclass(frozen=True)
class RelationshipUpsertResult:
    relationship: AssetRelationship
    created: bool


def resolve_source_system(db: Session, code: str) -> SourceSystem:
    system = db.scalar(select(SourceSystem).where(SourceSystem.code == code))
    if system is None:
        raise HTTPException(status_code=404, detail="Source system not found")
    return system


def resolve_asset_type(db: Session, code: str) -> AssetType:
    # Unity batches hold definitions only until their transaction commits.
    batch = current_batch(db)
    asset_type = batch.types.get(code) if batch is not None else None
    if asset_type is None:
        asset_type = db.scalar(select(AssetType).where(AssetType.code == code))
    if asset_type is None:
        raise HTTPException(status_code=422, detail=f"Unknown asset type: {code}")
    return asset_type


def find_asset_by_source_identity(
    db: Session,
    source_system_id: int,
    *,
    external_id: str | None,
    external_qualified_name: str | None,
) -> Asset | None:
    """`external_id` is the identity when the source has one; otherwise the
    qualified name identifies Assets that were stored without an external ID."""
    if external_id is not None:
        cached, asset = identity_lookup(db, source_system_id, external_id)
        if cached:
            return asset
        statement = select(Asset).where(
            Asset.source_system_id == source_system_id,
            Asset.external_id == external_id,
        )
    elif external_qualified_name is not None:
        statement = select(Asset).where(
            Asset.source_system_id == source_system_id,
            Asset.external_id.is_(None),
            Asset.external_qualified_name.collate("C") == external_qualified_name,
        )
    else:
        return None
    return db.scalar(
        # Exclusion hides catalogue results, but must never allocate a second source identity.
        statement.with_for_update(of=Asset).execution_options(
            populate_existing=True, include_excluded_assets=True
        )
    )


def _apply(asset: Asset | AssetRelationship, field: str, value: object) -> bool:
    if isinstance(value, _Unset) or getattr(asset, field) == value:
        return False
    setattr(asset, field, value)
    return True


def _flush_source_writes(db: Session) -> None:
    # Staged Unity application flushes validated writes at bounded phase boundaries.
    if db.info.get("unity_application") is None:
        db.flush()


def mark_asset_seen(
    db: Session, asset: Asset, seen_at: datetime | None = None
) -> Asset:
    """Record that the source reported this Asset; revives a `missing` one."""
    seen_at = seen_at or _utcnow()
    if asset.status == "missing":
        stage_existing(db, asset)
    if asset.last_seen_at is None or seen_at > asset.last_seen_at:
        asset.last_seen_at = seen_at
    if asset.first_discovered_at is None:
        asset.first_discovered_at = seen_at
    if asset.status == "missing":
        # Reappearance restores the person's last lifecycle choice rather than silently reactivating it.
        metadata = dict(asset.metadata_json or {})
        owner = metadata.get("_source_sync")
        if (
            isinstance(owner, dict)
            and owner.get("connector_type") == "unity_catalog"
            and metadata.get("_lifecycle_before_missing")
            not in ("active", "deprecated")
        ):
            # Legacy missing state without a synchronization receipt has no safe inferred lifecycle intent.
            _flush_source_writes(db)
            return asset
        previous = metadata.pop("_lifecycle_before_missing", "active")
        asset.status = "deprecated" if previous == "deprecated" else "active"
        asset.metadata_json = metadata or None
    _flush_source_writes(db)
    return asset


def upsert_asset_from_source(
    db: Session,
    *,
    source_system: SourceSystem,
    asset_type: AssetType,
    name: str,
    external_id: str | None = None,
    external_qualified_name: str | None = None,
    display_name: str | None | _Unset = UNSET,
    description: str | None | _Unset = UNSET,
    external_url: str | None | _Unset = UNSET,
    metadata_json: dict[str, JsonValue] | None | _Unset = UNSET,
    seen_at: datetime | None = None,
    matched: Asset | None | _Unset = UNSET,
) -> UpsertResult:
    """Create the Asset for this source identity or update the existing one.

    Fields passed as `UNSET` are left as they are. `metadata_updated_at` moves
    only when reported content actually changed; `last_seen_at` always moves.
    """
    if not source_system.is_active:
        raise HTTPException(status_code=409, detail="Source system is not active")
    if not asset_type.is_active:
        raise HTTPException(status_code=422, detail="Asset type is not active")
    if external_id is None and external_qualified_name is None:
        raise HTTPException(
            status_code=422,
            detail="A discovered asset needs an external ID or qualified name",
        )
    seen_at = seen_at or _utcnow()
    identity = {
        "external_id": external_id,
        "external_qualified_name": external_qualified_name,
    }
    # The reconciler can reuse its validated match; callers without a match retain ordinary identity lookup.
    asset = (
        find_asset_by_source_identity(db, source_system.id, **identity)
        if isinstance(matched, _Unset)
        else matched
    )
    created = asset is None
    if asset is None:
        asset = Asset(
            asset_type_id=asset_type.id,
            name=name,
            origin="discovered",
            source_system_id=source_system.id,
            first_discovered_at=seen_at,
            last_seen_at=seen_at,
            metadata_updated_at=seen_at,
            **identity,
            **{
                field: value
                for field, value in (
                    ("display_name", display_name),
                    ("description", description),
                    ("external_url", external_url),
                    ("metadata_json", metadata_json),
                )
                if not isinstance(value, _Unset)
            },
        )
        try:
            if db.info.get("unity_application") is not None:
                # Staged identity conflicts abort the entire receipt; a per-Asset recovery savepoint only forces redundant flushes.
                from app.unity_catalog.sync.application import current

                application = current(db)
                if (
                    application is not None
                    and application.defer_column_writes
                    and asset_type.code == "column"
                ):
                    # Columns have verified parents and no inventory children; their opaque IDs can be reserved before insertion.
                    asset.id = application.column_identifier(db)
                    asset.status = "active"
                    asset.asset_type = asset_type
                    db.add(asset)
                else:
                    db.add(asset)
                    db.flush()
            else:
                # Ordinary connectors retain concurrent identity adoption through their existing savepoint.
                with db.begin_nested():
                    db.add(asset)
        except IntegrityError:
            if db.info.get("unity_application") is not None:
                # A new colliding claim invalidates staged identity proof; never adopt a concurrent manual Asset.
                from app.connectors.errors import ConnectorIdentityError

                raise ConnectorIdentityError() from None
            # A concurrent run created it first; fall through to the update path.
            batch = db.info.pop("source_import_batch", None)
            try:
                asset = find_asset_by_source_identity(db, source_system.id, **identity)
            finally:
                if batch is not None:
                    db.info["source_import_batch"] = batch
            if asset is None:
                raise HTTPException(
                    status_code=409, detail="Asset could not be saved"
                ) from None
            created = False
    changed = created
    if not created:
        if asset.asset_type_id != asset_type.id:
            raise HTTPException(
                status_code=409,
                detail="The asset type of a source object cannot change",
            )
        stage_existing(db, asset)
        changed = any(
            [
                _apply(asset, "name", name),
                _apply(asset, "display_name", display_name),
                _apply(asset, "description", description),
                _apply(asset, "external_url", external_url),
                _apply(asset, "metadata_json", metadata_json),
                # A renamed source object keeps its external ID but gets a new name.
                external_id is not None
                and _apply(asset, "external_qualified_name", external_qualified_name),
            ]
        )
        if changed:
            asset.metadata_updated_at = seen_at
        from app.unity_catalog.sync.application import current

        application = current(db)
        if application is not None and asset.status != "missing":
            application.observe(asset)
        else:
            mark_asset_seen(db, asset, seen_at)
    # Creation or mark_asset_seen already flushed the identity needed by inventory and mapping.
    batch = current_batch(db, source_system.id)
    if batch is not None:
        batch.remember(asset)
        if created:
            batch.remember_created(asset)
    return UpsertResult(asset=asset, created=created, changed=changed)


def upsert_asset_attributes(
    db: Session,
    asset: Asset,
    values: dict[str, JsonValue],
    *,
    on_change: Callable[[int], None] | None = None,
) -> bool:
    """Set values; optionally report the number of changed definitions."""
    changed = attribute_service.apply_attribute_values(
        asset, values, db, on_change=on_change
    )
    _flush_source_writes(db)
    return changed


def upsert_asset_relationship(
    db: Session,
    *,
    relationship_type: AssetRelationshipType,
    source: Asset,
    target: Asset,
    metadata_json: dict[str, JsonValue] | None | _Unset = UNSET,
    matched: AssetRelationship | None | _Unset = UNSET,
) -> RelationshipUpsertResult:
    """Create the typed edge if absent; otherwise update its metadata."""
    if not relationship_type.is_active:
        raise HTTPException(status_code=422, detail="Relationship type is not active")
    # Reuse an exact batch edge only after its endpoints and type have been validated.
    if isinstance(matched, _Unset):
        existing = db.scalar(
            select(AssetRelationship).where(
                AssetRelationship.relationship_type_id == relationship_type.id,
                AssetRelationship.source_asset_id == source.id,
                AssetRelationship.target_asset_id == target.id,
            )
        )
    else:
        existing = matched
    if existing is not None:
        _apply(existing, "metadata_json", metadata_json)
        _flush_source_writes(db)
        return RelationshipUpsertResult(existing, created=False)
    _require_linkable(source, "Source")
    _require_linkable(target, "Target")
    validate_relationship(relationship_type, source, target)
    # A locked complete incoming-edge cache already proves absence for this serialized source transaction.
    batch = current_batch(db, target.source_system_id)
    if not (
        db.info.get("unity_application") is not None
        and batch is not None
        and target.id in batch.edge_targets
    ):
        _require_duplicate_free(db, relationship_type.id, source.id, target.id)
    relationship = AssetRelationship(
        relationship_type_id=relationship_type.id,
        source_asset_id=source.id,
        target_asset_id=target.id,
        **(
            {}
            if isinstance(metadata_json, _Unset)
            else {"metadata_json": metadata_json}
        ),
    )
    db.add(relationship)
    _flush_source_writes(db)
    return RelationshipUpsertResult(relationship, created=True)


def unseen_asset_windows(
    db: Session,
    source_system_id: int,
    *,
    sync_started_at: datetime,
    window_size: int,
    asset_type_ids: list[int] | None = None,
    qualified_name_roots: list[str] | None = None,
) -> Generator[Sequence[Asset]]:
    """Discovered, still-live Assets the run that began at `sync_started_at` never saw.

    Only valid after a complete successful run of the same scope (all asset
    types in `asset_type_ids`, or all when omitted); a partial or failed run
    would wrongly flag everything it did not reach. Qualified-name roots match
    the root itself or slash-delimited descendants, with case-sensitive escaped
    comparisons. An explicitly empty type/root scope matches nothing.
    """
    statement = select(Asset).where(
        Asset.source_system_id == source_system_id,
        Asset.origin == "discovered",
        Asset.status.in_(("active", "deprecated")),
        (Asset.last_seen_at.is_(None)) | (Asset.last_seen_at < sync_started_at),
    )
    if asset_type_ids == [] or qualified_name_roots == []:
        return
    if asset_type_ids is not None:
        statement = statement.where(Asset.asset_type_id.in_(asset_type_ids))
    if qualified_name_roots is not None:
        statement = statement.where(
            or_(
                *(
                    (Asset.external_qualified_name.collate("C") == root)
                    | Asset.external_qualified_name.collate("C").startswith(
                        root + "/", autoescape=True
                    )
                    for root in qualified_name_roots
                )
            )
        )
    # One server-side cursor keeps a single selection snapshot. PostgreSQL locks
    # candidates as they are fetched and retains those locks until the caller commits.
    statement = (
        statement.options(joinedload(Asset.asset_type))
        .order_by(Asset.id)
        .with_for_update(of=Asset)
        .execution_options(populate_existing=True, yield_per=window_size)
    )
    with db.scalars(statement) as candidates:
        yield from candidates.partitions(window_size)


def find_unseen_assets(
    db: Session,
    source_system_id: int,
    *,
    sync_started_at: datetime,
    asset_type_ids: list[int] | None = None,
    qualified_name_roots: list[str] | None = None,
) -> list[Asset]:
    """Collect a complete scope for list callers. Scan completion consumes windows directly."""
    from app.assets.history_service import WINDOW_SIZE

    # Preserve the list interface for callers that inspect candidates before marking them.
    return [
        asset
        for window in unseen_asset_windows(
            db,
            source_system_id,
            sync_started_at=sync_started_at,
            window_size=WINDOW_SIZE,
            asset_type_ids=asset_type_ids,
            qualified_name_roots=qualified_name_roots,
        )
        for asset in window
    ]


def mark_assets_missing(db: Session, assets: list[Asset]) -> int:
    """Flag Assets as removed from the source. Non-destructive and reversible:
    seeing the Asset again restores it."""
    if assets:
        require_background_contribution(
            db,
            CA.MATERIALIZE,
            [
                ContributionScope(CS.CATALOG_SCAN, asset.resolve_domain_id())
                for asset in assets
            ],
        )
    stage_existing_many(db, assets)
    count = 0
    for asset in assets:
        if asset.origin == "discovered" and asset.status in ("active", "deprecated"):
            # Keep the previous lifecycle choice beside retained source metadata for later reappearance.
            asset.metadata_json = {
                **(asset.metadata_json or {}),
                "_lifecycle_before_missing": asset.status,
            }
            asset.status = "missing"
            count += 1
    db.flush()
    return count
