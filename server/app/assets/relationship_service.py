"""Rules for generic typed relationships between technical Assets.

Nothing here knows about specific asset kinds: all structural constraints come
from the AssetRelationshipType record's optional allowed type pairs.
"""

from typing import Literal

from fastapi import HTTPException
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session, aliased, joinedload

from app.assets import attribute_service
from app.assets.access import require_asset_management
from app.assets.hierarchy import read_hierarchy
from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetRelationshipTypeConstraint,
    AssetType,
)
from app.assets.ownership_service import resolve_ownership
from app.assets.schemas import (
    AssetDataProductSummary,
    AssetDetailRead,
    AssetPageResponse,
    AssetRead,
    AssetRelationshipCreate,
    AssetRelationshipGroups,
    AssetRelationshipPageResponse,
    AssetRelationshipRead,
    AssetRelationshipTypeConstraintInput,
    AssetRelationshipTypeCreate,
    AssetRelationshipTypePageResponse,
    AssetRelationshipTypeRead,
    AssetRelationshipTypeUpdate,
    AssetRelationshipUpdate,
    AssetSummary,
    AssetTypeSummary,
)
from app.assets.service import (
    ASSET_TYPE_MANAGER_ROLES,
    _commit,
    _reject_nulls,
    _require_role,
    is_managed_manual_asset,
    read_asset,
)
from app.audit.service import set_audit_actor
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contributions import require_resource_contribution
from app.core.database.transactions import commit_deletion
from app.data_products.model import DataProduct, DataProductAsset
from app.source_systems.schemas import SourceSystemSummary
from app.users.model import User

Direction = Literal["incoming", "outgoing", "both"]
DETAIL_RELATIONSHIP_LIMIT = 100
NON_NULLABLE_TYPE_FIELDS = {"name", "allow_self", "is_active", "constraints"}
NON_NULLABLE_RELATIONSHIP_FIELDS = {
    "relationship_type_id",
    "source_asset_id",
    "target_asset_id",
}

_WITH_DETAILS = (
    joinedload(AssetRelationship.relationship_type).joinedload(
        AssetRelationshipType.constraints
    ),
    joinedload(AssetRelationship.source_asset).joinedload(Asset.asset_type),
    joinedload(AssetRelationship.target_asset).joinedload(Asset.asset_type),
)


# Relationship types


def list_relationship_types(
    db: Session,
    *,
    include_inactive: bool,
    offset: int,
    limit: int,
    search: str = "",
    active: bool | None = None,
) -> AssetRelationshipTypePageResponse:
    statement = select(AssetRelationshipType)
    if not include_inactive:
        statement = statement.where(AssetRelationshipType.is_active.is_(True))
    if active is not None:
        statement = statement.where(AssetRelationshipType.is_active.is_(active))
    term = search.strip()
    if term:
        statement = statement.where(
            or_(
                AssetRelationshipType.name.contains(term, autoescape=True),
                AssetRelationshipType.code.contains(term, autoescape=True),
                AssetRelationshipType.description.contains(term, autoescape=True),
            )
        )
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    items = db.scalars(
        statement.order_by(AssetRelationshipType.name, AssetRelationshipType.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return AssetRelationshipTypePageResponse(
        items=[AssetRelationshipTypeRead.model_validate(item) for item in items],
        total=total,
    )


def read_relationship_type(type_id: int, db: Session) -> AssetRelationshipType:
    relationship_type = db.get(AssetRelationshipType, type_id)
    if relationship_type is None:
        raise HTTPException(status_code=404, detail="Relationship type not found")
    return relationship_type


def _require_existing_asset_types(
    constraints: list[AssetRelationshipTypeConstraintInput], db: Session
) -> None:
    asset_type_ids = {
        asset_type_id
        for constraint in constraints
        for asset_type_id in (
            constraint.source_asset_type_id,
            constraint.target_asset_type_id,
        )
    }
    found = set(
        db.scalars(select(AssetType.id).where(AssetType.id.in_(asset_type_ids)))
        if asset_type_ids
        else []
    )
    if found != asset_type_ids:
        raise HTTPException(
            status_code=422, detail="Asset type constraint must be an existing type"
        )


def _build_constraints(
    constraints: list[AssetRelationshipTypeConstraintInput],
) -> list[AssetRelationshipTypeConstraint]:
    return [
        AssetRelationshipTypeConstraint(
            source_asset_type_id=constraint.source_asset_type_id,
            target_asset_type_id=constraint.target_asset_type_id,
        )
        for constraint in constraints
    ]


def _require_constraints_fit_relationships(
    type_id: int,
    constraints: list[AssetRelationshipTypeConstraintInput],
    db: Session,
) -> None:
    """Reject a new pair set that existing relationships of the type would violate."""
    if not constraints:
        return
    allowed = {(c.source_asset_type_id, c.target_asset_type_id) for c in constraints}
    source_type = aliased(Asset)
    target_type = aliased(Asset)
    used_pairs = db.execute(
        select(source_type.asset_type_id, target_type.asset_type_id)
        .select_from(AssetRelationship)
        .join(source_type, AssetRelationship.source_asset_id == source_type.id)
        .join(target_type, AssetRelationship.target_asset_id == target_type.id)
        .where(AssetRelationship.relationship_type_id == type_id)
        .distinct()
    ).all()
    if any((source, target) not in allowed for source, target in used_pairs):
        raise HTTPException(
            status_code=409,
            detail="Constraints cannot exclude asset type pairs used by existing relationships",
        )


def create_relationship_type(
    data: AssetRelationshipTypeCreate, db: Session, current_user: User
) -> AssetRelationshipType:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    _require_role(
        current_user, ASSET_TYPE_MANAGER_ROLES, "You cannot manage relationship types"
    )
    if db.scalar(
        select(AssetRelationshipType.id).where(AssetRelationshipType.code == data.code)
    ):
        raise HTTPException(
            status_code=409, detail="Relationship type code already exists"
        )
    _require_existing_asset_types(data.constraints, db)
    relationship_type = AssetRelationshipType(
        **data.model_dump(exclude={"constraints"}),
        constraints=_build_constraints(data.constraints),
    )
    db.add(relationship_type)
    return _commit(db, relationship_type, "Relationship type could not be saved")


def update_relationship_type(
    type_id: int,
    data: AssetRelationshipTypeUpdate,
    db: Session,
    current_user: User,
) -> AssetRelationshipType:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    _require_role(
        current_user, ASSET_TYPE_MANAGER_ROLES, "You cannot manage relationship types"
    )
    relationship_type = read_relationship_type(type_id, db)
    values = data.model_dump(exclude_unset=True)
    _reject_nulls(values, NON_NULLABLE_TYPE_FIELDS)
    if relationship_type.is_system_default and values.get("is_active") is False:
        raise HTTPException(
            status_code=409,
            detail="System default relationship types cannot be deactivated",
        )
    if (
        "allow_self" in values
        and values["allow_self"] != relationship_type.allow_self
        and _has_relationships(type_id, db)
    ):
        raise HTTPException(
            status_code=409,
            detail="Self-relationship setting cannot change while relationships use this type",
        )
    new_constraints = data.constraints
    values.pop("constraints", None)
    if new_constraints is not None:
        _require_existing_asset_types(new_constraints, db)
        _require_constraints_fit_relationships(type_id, new_constraints, db)
        _replace_constraints(relationship_type, new_constraints, db)
    for field, value in values.items():
        setattr(relationship_type, field, value)
    return _commit(db, relationship_type, "Relationship type could not be saved")


def _replace_constraints(
    relationship_type: AssetRelationshipType,
    constraints: list[AssetRelationshipTypeConstraintInput],
    db: Session,
) -> None:
    """Sync the pair set in place so unchanged pairs keep their rows."""
    wanted = {(c.source_asset_type_id, c.target_asset_type_id) for c in constraints}
    kept: set[tuple[int, int]] = set()
    for existing in list(relationship_type.constraints):
        pair = (existing.source_asset_type_id, existing.target_asset_type_id)
        if pair in wanted:
            kept.add(pair)
        else:
            relationship_type.constraints.remove(existing)
    db.flush()
    for source_id, target_id in sorted(wanted - kept):
        relationship_type.constraints.append(
            AssetRelationshipTypeConstraint(
                source_asset_type_id=source_id, target_asset_type_id=target_id
            )
        )


def deactivate_relationship_type(
    type_id: int, db: Session, current_user: User
) -> AssetRelationshipType:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    _require_role(
        current_user, ASSET_TYPE_MANAGER_ROLES, "You cannot manage relationship types"
    )
    relationship_type = read_relationship_type(type_id, db)
    if relationship_type.is_system_default:
        raise HTTPException(
            status_code=409,
            detail="System default relationship types cannot be deactivated",
        )
    relationship_type.is_active = False
    return _commit(db, relationship_type, "Relationship type could not be saved")


def _has_relationships(type_id: int, db: Session) -> bool:
    return (
        db.scalar(
            select(AssetRelationship.id)
            .where(AssetRelationship.relationship_type_id == type_id)
            .limit(1)
        )
        is not None
    )


# Relationships


def validate_relationship(
    relationship_type: AssetRelationshipType, source: Asset, target: Asset
) -> None:
    """Raise 422 unless the source/target pair satisfies the type definition."""
    if source.id == target.id and not relationship_type.allow_self:
        raise HTTPException(
            status_code=422,
            detail="This relationship type does not allow self-relationships",
        )
    if relationship_type.constraints and not any(
        constraint.source_asset_type_id == source.asset_type_id
        and constraint.target_asset_type_id == target.asset_type_id
        for constraint in relationship_type.constraints
    ):
        raise HTTPException(
            status_code=422,
            detail="This source and target asset type combination is not allowed for this relationship type",
        )


def _require_duplicate_free(
    db: Session,
    type_id: int,
    source_id: int,
    target_id: int,
    relationship_id: int | None = None,
) -> None:
    statement = select(AssetRelationship.id).where(
        AssetRelationship.relationship_type_id == type_id,
        AssetRelationship.source_asset_id == source_id,
        AssetRelationship.target_asset_id == target_id,
    )
    if relationship_id is not None:
        statement = statement.where(AssetRelationship.id != relationship_id)
    if db.scalar(statement.limit(1)) is not None:
        raise HTTPException(status_code=409, detail="This relationship already exists")


def _get_asset(asset_id: int, label: str, db: Session) -> Asset:
    asset = db.get(
        Asset, asset_id, with_for_update={"of": Asset}, populate_existing=True
    )
    if asset is None:
        raise HTTPException(status_code=422, detail=f"{label} asset must exist")
    return asset


def _require_linkable(asset: Asset, label: str) -> None:
    if asset.status == "archived":
        raise HTTPException(
            status_code=422, detail=f"{label} asset is archived and cannot be linked"
        )


def read_relationship(relationship_id: int, db: Session) -> AssetRelationship:
    relationship = db.scalar(
        select(AssetRelationship)
        .options(*_WITH_DETAILS)
        .where(AssetRelationship.id == relationship_id)
    )
    if relationship is None:
        raise HTTPException(status_code=404, detail="Relationship not found")
    return relationship


def _require_generic_relationship_edit(
    relationship_type: AssetRelationshipType, source: Asset, target: Asset
) -> None:
    # Changing Manual containment also changes the Column's locator and version.
    if relationship_type.code == "contains" and (
        is_managed_manual_asset(source) or is_managed_manual_asset(target)
    ):
        raise HTTPException(422, "Use the Manual Asset API to change containment")


def create_relationship(
    data: AssetRelationshipCreate, db: Session, current_user: User
) -> AssetRelationship:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    relationship_type = db.get(AssetRelationshipType, data.relationship_type_id)
    if relationship_type is None or not relationship_type.is_active:
        raise HTTPException(
            status_code=422,
            detail="Relationship type must be an existing active relationship type",
        )
    source = _get_asset(data.source_asset_id, "Source", db)
    target = _get_asset(data.target_asset_id, "Target", db)
    require_asset_management(db, current_user, source)
    require_resource_contribution(db, current_user, source, CA.RELATIONSHIPS)
    require_asset_management(db, current_user, target)
    require_resource_contribution(db, current_user, target, CA.RELATIONSHIPS)
    _require_generic_relationship_edit(relationship_type, source, target)
    _require_linkable(source, "Source")
    _require_linkable(target, "Target")
    validate_relationship(relationship_type, source, target)
    _require_duplicate_free(db, relationship_type.id, source.id, target.id)
    relationship = AssetRelationship(**data.model_dump())
    db.add(relationship)
    _commit(db, relationship, "Relationship could not be saved")
    return read_relationship(relationship.id, db)


def update_relationship(
    relationship_id: int,
    data: AssetRelationshipUpdate,
    db: Session,
    current_user: User,
) -> AssetRelationship:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    relationship = read_relationship(relationship_id, db)
    # Updating an edge requires custody over both old and proposed endpoints.
    require_asset_management(
        db, current_user, _get_asset(relationship.source_asset_id, "Source", db)
    )
    require_asset_management(
        db, current_user, _get_asset(relationship.target_asset_id, "Target", db)
    )
    for identity in (relationship.source_asset_id, relationship.target_asset_id):
        require_resource_contribution(
            db, current_user, _get_asset(identity, "Endpoint", db), CA.RELATIONSHIPS
        )
    _require_generic_relationship_edit(
        relationship.relationship_type,
        relationship.source_asset,
        relationship.target_asset,
    )
    values = data.model_dump(exclude_unset=True)
    _reject_nulls(values, NON_NULLABLE_RELATIONSHIP_FIELDS)
    type_id = values.get("relationship_type_id", relationship.relationship_type_id)
    source_id = values.get("source_asset_id", relationship.source_asset_id)
    target_id = values.get("target_asset_id", relationship.target_asset_id)
    relationship_type = db.get(AssetRelationshipType, type_id)
    if relationship_type is None or (
        type_id != relationship.relationship_type_id and not relationship_type.is_active
    ):
        raise HTTPException(
            status_code=422,
            detail="Relationship type must be an existing active relationship type",
        )
    source = _get_asset(source_id, "Source", db)
    target = _get_asset(target_id, "Target", db)
    require_asset_management(db, current_user, source)
    require_resource_contribution(db, current_user, source, CA.RELATIONSHIPS)
    require_asset_management(db, current_user, target)
    require_resource_contribution(db, current_user, target, CA.RELATIONSHIPS)
    _require_generic_relationship_edit(relationship_type, source, target)
    if source_id != relationship.source_asset_id:
        _require_linkable(source, "Source")
    if target_id != relationship.target_asset_id:
        _require_linkable(target, "Target")
    validate_relationship(relationship_type, source, target)
    _require_duplicate_free(db, type_id, source_id, target_id, relationship.id)
    for field, value in values.items():
        setattr(relationship, field, value)
    _commit(db, relationship, "Relationship could not be saved")
    return read_relationship(relationship_id, db)


def delete_relationship(relationship_id: int, db: Session, current_user: User) -> None:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    relationship = db.get(AssetRelationship, relationship_id)
    if relationship is None:
        raise HTTPException(status_code=404, detail="Relationship not found")
    require_asset_management(
        db, current_user, _get_asset(relationship.source_asset_id, "Source", db)
    )
    require_asset_management(
        db, current_user, _get_asset(relationship.target_asset_id, "Target", db)
    )
    for identity in (relationship.source_asset_id, relationship.target_asset_id):
        require_resource_contribution(
            db, current_user, _get_asset(identity, "Endpoint", db), CA.RELATIONSHIPS
        )
    _require_generic_relationship_edit(
        relationship.relationship_type,
        relationship.source_asset,
        relationship.target_asset,
    )
    from app.source_systems.lineage_model import SourceLineageObservation

    # A manual removal cannot erase an edge still independently supported by imported provider evidence.
    if db.scalar(
        select(SourceLineageObservation.id)
        .where(SourceLineageObservation.relationship_id == relationship_id)
        .limit(1)
    ):
        raise HTTPException(
            409, "Imported provider evidence still supports this relationship"
        )
    db.delete(relationship)
    commit_deletion(db, "Relationship could not be deleted")


def relationship_inventory_filters(
    relationship_type_code: str | None,
    target_asset_type_codes: list[str] | None,
) -> list[ColumnElement[bool]]:
    # Filter containment inventories before counting and paging, including public catalogue reads.
    conditions: list[ColumnElement[bool]] = []
    if relationship_type_code:
        conditions.append(
            AssetRelationship.relationship_type.has(
                AssetRelationshipType.code == relationship_type_code
            )
        )
    if target_asset_type_codes:
        conditions.append(
            AssetRelationship.target_asset.has(
                Asset.asset_type.has(AssetType.code.in_(target_asset_type_codes))
            )
        )
    return conditions


def _relationship_page(
    db: Session,
    asset_id: int,
    direction: Direction,
    type_ids: list[int] | None,
    offset: int,
    limit: int,
    relationship_type_code: str | None = None,
    target_asset_type_codes: list[str] | None = None,
) -> AssetRelationshipPageResponse:
    if direction == "incoming":
        condition = AssetRelationship.target_asset_id == asset_id
    elif direction == "outgoing":
        condition = AssetRelationship.source_asset_id == asset_id
    else:
        condition = or_(
            AssetRelationship.source_asset_id == asset_id,
            AssetRelationship.target_asset_id == asset_id,
        )
    conditions = [
        condition,
        *relationship_inventory_filters(
            relationship_type_code, target_asset_type_codes
        ),
    ]
    if type_ids:
        conditions.append(AssetRelationship.relationship_type_id.in_(type_ids))
    total = (
        db.scalar(
            select(func.count()).select_from(AssetRelationship).where(*conditions)
        )
        or 0
    )
    relationships = (
        db.scalars(
            select(AssetRelationship)
            .options(*_WITH_DETAILS)
            .where(*conditions)
            .order_by(AssetRelationship.id)
            .offset(offset)
            .limit(limit)
        )
        .unique()
        .all()
    )
    related_assets = {
        asset.id: asset
        for relationship in relationships
        for asset in (relationship.source_asset, relationship.target_asset)
    }
    column_assets = [
        asset for asset in related_assets.values() if asset.asset_type.code == "column"
    ]
    attributes_by_asset = attribute_service.build_attributes_for_assets(
        column_assets, db
    )

    def summary(asset: Asset) -> AssetSummary:
        return AssetSummary(
            id=asset.id,
            asset_type_id=asset.asset_type_id,
            name=asset.name,
            display_name=asset.display_name,
            description=asset.description,
            status=asset.status,
            external_qualified_name=asset.external_qualified_name,
            asset_type=AssetTypeSummary.model_validate(asset.asset_type),
            attributes=attributes_by_asset.get(asset.id),
        )

    items = [
        AssetRelationshipRead(
            id=relationship.id,
            relationship_type_id=relationship.relationship_type_id,
            source_asset_id=relationship.source_asset_id,
            target_asset_id=relationship.target_asset_id,
            metadata_json=relationship.metadata_json,
            relationship_type=AssetRelationshipTypeRead.model_validate(
                relationship.relationship_type
            ),
            source_asset=summary(relationship.source_asset),
            target_asset=summary(relationship.target_asset),
            created_at=relationship.created_at,
            updated_at=relationship.updated_at,
        )
        for relationship in relationships
    ]
    return AssetRelationshipPageResponse(
        items=items,
        total=total,
    )


def list_asset_relationships(
    asset_id: int,
    db: Session,
    *,
    direction: Direction,
    relationship_type_ids: list[int] | None,
    offset: int,
    limit: int,
    relationship_type_code: str | None = None,
    target_asset_type_codes: list[str] | None = None,
) -> AssetRelationshipPageResponse:
    read_asset(asset_id, db)
    return _relationship_page(
        db,
        asset_id,
        direction,
        relationship_type_ids,
        offset,
        limit,
        relationship_type_code,
        target_asset_type_codes,
    )


def read_asset_detail(
    asset_id: int, db: Session, *, include_relationships: bool
) -> AssetDetailRead:
    asset = read_asset(asset_id, db)
    products = db.scalars(
        select(DataProduct)
        .join(DataProductAsset, DataProductAsset.data_product_id == DataProduct.id)
        .where(DataProductAsset.asset_id == asset_id)
        .order_by(DataProduct.id)
    ).all()
    # Detail actions need the actual accountable domain, including unmaterialized Source defaults.
    base = AssetRead.model_validate(asset).model_copy(
        update={"effective_data_domain_id": asset.effective_domain_id}
    )
    detail = AssetDetailRead(
        **base.model_dump(),
        asset_type=AssetTypeSummary.model_validate(asset.asset_type),
        source_system=(
            SourceSystemSummary.model_validate(asset.source_system)
            if asset.source_system is not None
            else None
        ),
        attributes=attribute_service.build_attributes(asset, db),
        ownership=resolve_ownership(asset, db),
        hierarchy=read_hierarchy(asset, db),
        data_product=(
            AssetDataProductSummary.model_validate(products[0]) if products else None
        ),
        data_products=[
            AssetDataProductSummary.model_validate(product) for product in products
        ],
    )
    if include_relationships:
        incoming = _relationship_page(
            db, asset_id, "incoming", None, 0, DETAIL_RELATIONSHIP_LIMIT
        )
        outgoing = _relationship_page(
            db, asset_id, "outgoing", None, 0, DETAIL_RELATIONSHIP_LIMIT
        )
        detail.relationships = AssetRelationshipGroups(
            incoming=incoming.items,
            outgoing=outgoing.items,
            incoming_total=incoming.total,
            outgoing_total=outgoing.total,
        )
    return detail


def list_related_assets(
    asset_id: int,
    db: Session,
    *,
    role: Literal["parents", "children"],
    relationship_type_ids: list[int] | None,
    offset: int,
    limit: int,
) -> AssetPageResponse:
    """Parents are sources of incoming edges; children are targets of outgoing edges."""
    read_asset(asset_id, db)
    if role == "children":
        anchor, other = (
            AssetRelationship.source_asset_id,
            AssetRelationship.target_asset_id,
        )
    else:
        anchor, other = (
            AssetRelationship.target_asset_id,
            AssetRelationship.source_asset_id,
        )
    edges = select(other).where(anchor == asset_id)
    if relationship_type_ids:
        edges = edges.where(
            AssetRelationship.relationship_type_id.in_(relationship_type_ids)
        )
    statement = select(Asset).where(Asset.id.in_(edges))
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    items = db.scalars(
        statement.order_by(Asset.name, Asset.id).offset(offset).limit(limit)
    ).all()
    return AssetPageResponse(
        items=[AssetRead.model_validate(item) for item in items], total=total
    )
