"""Reassign complete catalog/schema hierarchies while retaining catalogue identities."""

import hashlib
import hmac
import json
from collections import Counter
from typing import cast

from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select, tuple_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import CTE, Subquery

from app.assets.history_service import finalize_history_unit, stage_existing_many
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import ContributionScope, require_contribution
from app.core.config import encryption_key
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.move_schemas import (
    AssetMoveConflict,
    AssetMoveItem,
    AssetMovePage,
    AssetMovePreview,
    AssetMoveRequest,
    AssetMoveResult,
    AssetMoveValidation,
    AssetMoveValidationRequest,
    MoveKind,
)
from app.source_systems.scan_model import DiscoveredContainer
from app.users.model import User

KINDS: tuple[MoveKind, ...] = ("catalog", "schema", "database")


def _edges() -> Subquery:
    # Only active physical containment expands the move; Data Flow remains attached by stable IDs.
    relationship = AssetRelationship.__table__
    kind = AssetRelationshipType.__table__
    return (
        select(
            relationship.c.source_asset_id.label("parent"),
            relationship.c.target_asset_id.label("child"),
        )
        .join(kind, kind.c.id == relationship.c.relationship_type_id)
        .where(kind.c.code == "contains", kind.c.is_active.is_(True))
        .subquery()
    )


def _tree(ids: list[int]) -> CTE:
    # UNION terminates cycles and deduplicates shared descendants without trusting names or locators.
    a = Asset.__table__
    edges = _edges()
    tree = (
        select(a.c.id.label("root"), a.c.id)
        .where(a.c.id.in_(ids))
        .cte("move_tree", recursive=True)
    )
    return tree.union(
        select(tree.c.root, edges.c.child).join(edges, edges.c.parent == tree.c.id)
    )


def _items(db: Session, ids: list[int]) -> list[AssetMoveItem]:
    # Count the full hierarchy, including scan-excluded Assets, for only the displayed roots.
    if not ids:
        return []
    tree = _tree(ids)
    counts = dict(
        db.execute(select(tree.c.root, (func.count() - 1)).group_by(tree.c.root)).all()
    )
    parent = Asset.__table__.alias("move_catalog")
    edges = _edges()
    catalogs = dict(
        db.execute(
            select(edges.c.child, func.min(parent.c.name))
            .join(parent, parent.c.id == edges.c.parent)
            .join(AssetType, AssetType.id == parent.c.asset_type_id)
            .where(edges.c.child.in_(ids), AssetType.code == "catalog")
            .group_by(edges.c.child)
        ).all()
    )
    rows = db.execute(
        select(
            Asset.id,
            Asset.name,
            Asset.source_system_id,
            SourceSystem.name.label("source_name"),
            AssetType.code,
        )
        .join(AssetType)
        .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
        .where(Asset.id.in_(ids))
        .execution_options(include_excluded_assets=True)
    ).all()
    by_id = {
        row.id: AssetMoveItem(
            id=row.id,
            name=row.name,
            source_system_id=row.source_system_id,
            source_system_name=row.source_name or "No source system",
            catalog=row.name if row.code == "catalog" else catalogs.get(row.id),
            kind=row.code,
            child_count=counts[row.id],
        )
        for row in rows
    }
    return [by_id[identity] for identity in ids if identity in by_id]


def list_items(
    db: Session,
    actor: User,
    *,
    search: str = "",
    source_id: int | None = None,
    kind: MoveKind | None = None,
    offset: int = 0,
    limit: int = 12,
) -> AssetMovePage:
    # This cross-source maintenance overview is reserved for Administrators, including hidden inventory.
    policy.require_admin(actor)
    parent = Asset.__table__.alias("search_catalog")
    edges = _edges()
    parent_match = (
        select(edges.c.child)
        .join(parent, parent.c.id == edges.c.parent)
        .join(AssetType, AssetType.id == parent.c.asset_type_id)
        .where(
            AssetType.code == "catalog",
            parent.c.name.icontains(search, autoescape=True),
        )
    )
    query = (
        select(Asset.id)
        .join(AssetType)
        .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
        .where(AssetType.code.in_(KINDS))
    )
    if source_id is not None:
        query = query.where(Asset.source_system_id == source_id)
    if kind is not None:
        query = query.where(AssetType.code == kind)
    if search.strip():
        query = query.where(
            or_(
                Asset.name.icontains(search.strip(), autoescape=True),
                func.coalesce(SourceSystem.name, "No source system").icontains(
                    search.strip(), autoescape=True
                ),
                Asset.id.in_(parent_match),
            )
        )
    options = {"include_excluded_assets": True}
    total = (
        db.scalar(
            select(func.count())
            .select_from(query.subquery())
            .execution_options(**options)
        )
        or 0
    )
    ids = list(
        db.scalars(
            query.order_by(SourceSystem.name, Asset.name, Asset.id)
            .offset(offset)
            .limit(limit)
            .execution_options(**options)
        )
    )
    return AssetMovePage(items=_items(db, ids), total=total)


def _selection(
    db: Session, ids: list[int], *, lock: bool = False
) -> tuple[list[int], list[Asset]]:
    # Revalidate every submitted parent, so forged table/column selections never expand write authority.
    ids = sorted(set(ids))
    kinds = list(
        db.execute(
            select(Asset.id, AssetType.code)
            .join(AssetType)
            .where(Asset.id.in_(ids))
            .execution_options(include_excluded_assets=True)
        ).all()
    )
    if len(kinds) != len(ids):
        raise HTTPException(404, "One or more selected Assets no longer exist")
    if any(code not in KINDS for _, code in kinds):
        raise HTTPException(422, "Select only catalogs, schemas or databases")
    tree = _tree(ids)
    pairs = list(db.execute(select(tree.c.root, tree.c.id)).all())
    descendants = {child for root, child in pairs if root != child and child in ids}
    roots_ids = [identity for identity in ids if identity not in descendants]
    if not roots_ids:
        raise HTTPException(409, "The selected hierarchy contains a cycle")
    query = (
        select(Asset)
        .where(Asset.id.in_({child for _, child in pairs}))
        .order_by(Asset.id)
    )
    if lock:
        query = query.with_for_update(of=Asset)
    assets = list(
        db.scalars(
            query.execution_options(
                include_excluded_assets=True, populate_existing=True
            )
        ).unique()
    )
    return roots_ids, assets


def _token(db: Session, actor: User, roots: list[int], assets: list[Asset]) -> str:
    # Any changed Asset, moved parent or changed population invalidates the reviewed selection.
    edges = _edges()
    identities = [a.id for a in assets]
    links = sorted(
        db.execute(
            select(edges.c.parent, edges.c.child).where(
                or_(edges.c.parent.in_(identities), edges.c.child.in_(identities))
            )
        ).all()
    )
    payload = json.dumps(
        [
            actor.id,
            roots,
            [(a.id, a.source_system_id, a.updated_at.isoformat()) for a in assets],
            [list(link) for link in links],
        ],
        separators=(",", ":"),
    )
    return hmac.new(
        encryption_key().get_secret_value().encode(), payload.encode(), hashlib.sha256
    ).hexdigest()


def preview(db: Session, actor: User, ids: list[int]) -> AssetMovePreview:
    # Overlapping selections count each physical Asset once and show only independently moved parents.
    policy.require_admin(actor)
    roots, assets = _selection(db, ids)
    return AssetMovePreview(
        items=_items(db, roots),
        asset_count=len(assets),
        child_count=len(assets) - len(roots),
        token=_token(db, actor, roots, assets),
    )


def _validation_token(actor: User, preview_token: str, destination_id: int) -> str:
    # A successful Validate decision applies only to this actor, reviewed population and destination.
    payload = f"asset-move-validation:v1:{actor.id}:{destination_id}:{preview_token}"
    return hmac.new(
        encryption_key().get_secret_value().encode(), payload.encode(), hashlib.sha256
    ).hexdigest()


def _name_conflicts(
    db: Session, assets: list[Asset], destination: SourceSystem
) -> list[AssetMoveConflict]:
    # Use Marketplace's case/accent-insensitive name semantics for every moving container, including children.
    key = func.marketplace_search_key(Asset.name.collate("C"))
    rows = db.execute(
        select(AssetType.code, Asset.name, key.label("name_key"))
        .join(AssetType)
        .where(Asset.id.in_([a.id for a in assets]), AssetType.code.in_(KINDS))
        .order_by(Asset.id)
        .execution_options(include_excluded_assets=True)
    ).all()
    counts = Counter((kind, name_key) for kind, _name, name_key in rows)
    if not counts:
        return []
    existing = {
        (kind, name_key)
        for kind, name_key in db.execute(
            select(AssetType.code, key)
            .join(AssetType)
            .where(
                Asset.source_system_id == destination.id,
                tuple_(AssetType.code, key).in_(list(counts)),
            )
            .execution_options(include_excluded_assets=True)
        )
    }
    conflicts = []
    seen: set[tuple[str, str]] = set()
    for kind, name, name_key in rows:
        identity = (kind, name_key)
        if identity in seen:
            continue
        seen.add(identity)
        if identity in existing:
            message = (
                f'{kind.capitalize()} "{name}" already exists in "{destination.name}".'
            )
        elif counts[identity] > 1:
            message = f'More than one selected {kind} is named "{name}". Container names must be unique within the destination source system.'
        else:
            continue
        conflicts.append(
            AssetMoveConflict(kind=cast(MoveKind, kind), name=name, message=message)
        )
    return conflicts


def _require_unique_identities(
    db: Session, assets: list[Asset], destination_id: int
) -> None:
    # Destination uniqueness also covers hidden Assets and collisions between different selected Sources.
    external_ids = [a.external_id for a in assets if a.external_id is not None]
    names = [
        a.external_qualified_name
        for a in assets
        if a.external_id is None and a.external_qualified_name is not None
    ]
    if (
        len(external_ids) != len(set(external_ids))
        or len(names) != len(set(names))
        or db.scalar(
            select(Asset.id)
            .where(
                Asset.source_system_id == destination_id,
                or_(
                    Asset.external_id.in_(external_ids),
                    (Asset.external_id.is_(None))
                    & Asset.external_qualified_name.in_(names),
                ),
            )
            .limit(1)
            .execution_options(include_excluded_assets=True)
        )
    ):
        raise HTTPException(
            409, "Asset identities conflict in the destination Source system"
        )


def validate(
    db: Session, actor: User, data: AssetMoveValidationRequest
) -> AssetMoveValidation:
    # Validation reads current catalogue state without moving Assets or capturing history.
    policy.require_admin(actor)
    roots, assets = _selection(db, data.asset_ids)
    if not hmac.compare_digest(data.token, _token(db, actor, roots, assets)):
        raise HTTPException(
            409, "The selected Assets changed. Review the selection again"
        )
    destination = db.get(
        SourceSystem, data.destination_source_system_id, populate_existing=True
    )
    if destination is None:
        raise HTTPException(404, "Source system not found")
    if not destination.is_active or destination.is_deleting:
        raise HTTPException(409, "Choose an active destination source system")
    if any(asset.source_system_id == destination.id for asset in assets):
        raise HTTPException(409, "The destination already contains selected Assets")
    conflicts = _name_conflicts(db, assets, destination)
    if conflicts:
        return AssetMoveValidation(valid=False, conflicts=conflicts)
    _require_unique_identities(db, assets, destination.id)
    return AssetMoveValidation(
        valid=True,
        conflicts=[],
        validation_token=_validation_token(actor, data.token, destination.id),
    )


def move(db: Session, actor: User, data: AssetMoveRequest) -> AssetMoveResult:
    # Source locks serialize the reassignment with scan claims, configuration changes and Source deletion.
    policy.require_admin(actor)
    set_audit_actor(db, actor)
    try:
        roots, initial = _selection(db, data.asset_ids)
        source_ids = {
            a.source_system_id for a in initial if a.source_system_id is not None
        } | {data.destination_source_system_id}
        sources = list(
            db.scalars(
                select(SourceSystem)
                .where(SourceSystem.id.in_(source_ids))
                .order_by(SourceSystem.id)
                .with_for_update(of=SourceSystem)
                .execution_options(populate_existing=True)
            ).unique()
        )
        if len(sources) != len(source_ids):
            raise HTTPException(404, "Source system not found")
        destination = next(
            s for s in sources if s.id == data.destination_source_system_id
        )
        if not destination.is_active or any(s.is_deleting for s in sources):
            raise HTTPException(
                409, "Choose an active destination and reload the source systems"
            )
        if db.scalar(
            select(SourceSystemSyncRun.id)
            .where(
                SourceSystemSyncRun.source_system_id.in_(source_ids),
                SourceSystemSyncRun.status.in_(("queued", "running")),
            )
            .limit(1)
        ):
            raise HTTPException(
                409,
                "Finish or cancel queued and running source scans before moving Assets",
            )
        roots, assets = _selection(db, data.asset_ids, lock=True)
        if not hmac.compare_digest(data.token, _token(db, actor, roots, assets)) or any(
            a.source_system_id not in source_ids and a.source_system_id is not None
            for a in assets
        ):
            raise HTTPException(
                409, "The selected Assets changed. Review the selection again"
            )
        if not hmac.compare_digest(
            data.validation_token, _validation_token(actor, data.token, destination.id)
        ):
            raise HTTPException(
                409, "Validate the selected Assets for this destination before moving"
            )
        if any(a.source_system_id == destination.id for a in assets):
            raise HTTPException(409, "The destination already contains selected Assets")
        identities = [a.id for a in assets]
        edges = _edges()
        relationships = list(
            db.execute(
                select(edges.c.parent, edges.c.child).where(
                    or_(edges.c.parent.in_(identities), edges.c.child.in_(identities))
                )
            ).all()
        )
        by_id = {a.id: a for a in assets}
        for parent, child in relationships:
            if (
                parent in by_id
                and child in by_id
                and by_id[parent].source_system_id != by_id[child].source_system_id
            ):
                raise HTTPException(
                    409,
                    "The hierarchy crosses Source systems; resolve its containment before moving",
                )
            if child in by_id and parent not in by_id and child not in roots:
                raise HTTPException(
                    409, "A child Asset has another parent outside this selection"
                )
        # Reject cycles inside the chosen population rather than silently moving a malformed hierarchy.
        incoming = Counter(
            child
            for parent, child in relationships
            if parent in by_id and child in by_id
        )
        ready = [identity for identity in identities if not incoming[identity]]
        visited = 0
        children: dict[int, list[int]] = {}
        for parent, child in relationships:
            if parent in by_id and child in by_id:
                children.setdefault(parent, []).append(child)
        while ready:
            visited += 1
            for child in children.get(ready.pop(), []):
                incoming[child] -= 1
                if not incoming[child]:
                    ready.append(child)
        if visited != len(assets):
            raise HTTPException(409, "The selected hierarchy contains a cycle")
        # Domain stewardship stays with the Assets even when technical custody changes to the destination.
        scopes = {a.effective_domain_id for a in assets}
        require_contribution(
            db,
            actor,
            authorized=True,
            action=CA.EDIT,
            scopes=[ContributionScope(CS.DATA_ASSET, domain) for domain in scopes],
        )
        # Detaching a selected Schema also changes its old parent's governed containment links.
        detached_parents = {
            parent
            for parent, child in relationships
            if child in roots and parent not in by_id
        }
        if detached_parents:
            relationship_domains = set(
                db.scalars(
                    select(Asset.effective_domain_id)
                    .where(Asset.id.in_(detached_parents | set(roots)))
                    .execution_options(include_excluded_assets=True)
                )
            )
            require_contribution(
                db,
                actor,
                authorized=True,
                action=CA.RELATIONSHIPS,
                scopes=[
                    ContributionScope(CS.DATA_ASSET, domain)
                    for domain in relationship_domains
                ],
            )
        conflicts = _name_conflicts(db, assets, destination)
        if conflicts:
            raise HTTPException(
                409, conflicts[0].message + " Validate the selection again."
            )
        _require_unique_identities(db, assets, destination.id)
        # Imported inventory may remain as provider evidence but must release its current Asset association.
        db.execute(
            update(DiscoveredContainer)
            .where(DiscoveredContainer.imported_asset_id.in_(identities))
            .values(imported_asset_id=None)
        )
        # A selected Schema leaves its old Catalog; internal containment and every Data Flow edge survive.
        db.execute(
            delete(AssetRelationship).where(
                AssetRelationship.relationship_type_id.in_(
                    select(AssetRelationshipType.id).where(
                        AssetRelationshipType.code == "contains"
                    )
                ),
                AssetRelationship.target_asset_id.in_(roots),
                AssetRelationship.source_asset_id.not_in(identities),
            )
        )
        for offset in range(0, len(assets), 500):
            batch = assets[offset : offset + 500]
            stage_existing_many(db, batch)
            for asset in batch:
                asset.data_domain_id = asset.effective_domain_id
                asset.assignment_mode = (
                    "explicit"
                    if asset.data_domain_id is not None
                    else asset.resolved_domain_kind
                )
                asset.source_system_id = destination.id
                asset.discovery_container_id = None
                asset.assignment_policy_id = None
                asset.assignment_rule_id = None
                asset.filter_group_id = None
                asset.filter_group_policy_id = None
                asset.filter_group_rule_index = None
            finalize_history_unit(db, asset_ids=[a.id for a in batch])
        db.commit()
        return AssetMoveResult(moved_count=len(assets))
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "Asset identities or relationships changed; reload and try again"
        ) from None
    except Exception:
        db.rollback()
        raise
