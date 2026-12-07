"""Rules for configurable asset attributes.

Definitions (`AssetAttributeType`) belong to one AssetType and are managed by
admins; values are set by asset managers. Definitions are deactivated, never
deleted. A required attribute cannot be removed; defaults are applied when an
asset is created, and missing required values are reported on read.
"""

from collections.abc import Callable

from fastapi import HTTPException
from pydantic import JsonValue
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.assets.access import require_asset_management
from app.assets.attribute_values import make_rows, normalize_value, read_value
from app.assets.history_service import stage_existing
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetType,
    AttributeDataType,
)
from app.assets.schemas import (
    AssetAttributeRead,
    AssetAttributes,
    AssetAttributeTypeAdminPageResponse,
    AssetAttributeTypeCreate,
    AssetAttributeTypeListItem,
    AssetAttributeTypePageResponse,
    AssetAttributeTypeRead,
    AssetAttributeTypeUpdate,
    AssetTypeSummary,
)
from app.assets.service import (
    ASSET_TYPE_MANAGER_ROLES,
    _commit,
    _reject_nulls,
    _require_role,
    _utcnow,
    read_asset,
    read_asset_type,
)
from app.assets.source_batch import current_batch
from app.audit.service import set_audit_actor
from app.authorization.contributions import require_resource_contribution
from app.users.model import User

NON_NULLABLE_FIELDS = {
    "name",
    "data_type",
    "is_required",
    "is_multi_value",
    "sort_order",
    "is_active",
}
FROZEN_WHEN_USED = ("data_type", "is_multi_value")
MANAGE_DEFINITIONS = "You cannot manage attribute definitions"


# Definitions


def list_attribute_definitions(
    db: Session,
    *,
    include_inactive: bool,
    search: str,
    data_type: AttributeDataType | None,
    active: bool | None,
    asset_type_id: int | None,
    offset: int,
    limit: int,
) -> AssetAttributeTypeAdminPageResponse:
    statement = select(AssetAttributeType, AssetType).join(
        AssetType, AssetType.id == AssetAttributeType.asset_type_id
    )
    if not include_inactive:
        statement = statement.where(AssetAttributeType.is_active.is_(True))
    if active is not None:
        statement = statement.where(AssetAttributeType.is_active.is_(active))
    if data_type is not None:
        statement = statement.where(AssetAttributeType.data_type == data_type)
    if asset_type_id is not None:
        statement = statement.where(AssetAttributeType.asset_type_id == asset_type_id)
    term = search.strip()
    if term:
        statement = statement.where(
            or_(
                AssetAttributeType.name.contains(term, autoescape=True),
                AssetAttributeType.code.contains(term, autoescape=True),
                AssetAttributeType.description.contains(term, autoescape=True),
            )
        )
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    has_values = (
        select(AssetAttributeValue.id)
        .where(AssetAttributeValue.attribute_type_id == AssetAttributeType.id)
        .exists()
    )
    rows = db.execute(
        statement.add_columns(has_values)
        .order_by(
            AssetAttributeType.name,
            AssetType.name,
            AssetAttributeType.id,
        )
        .offset(offset)
        .limit(limit)
    ).all()
    return AssetAttributeTypeAdminPageResponse(
        items=[
            AssetAttributeTypeListItem(
                **AssetAttributeTypeRead.model_validate(definition).model_dump(),
                asset_type=AssetTypeSummary.model_validate(asset_type),
                has_values=used,
            )
            for definition, asset_type, used in rows
        ],
        total=total,
    )


def _validate_default(
    data_type: AttributeDataType, is_multi_value: bool, default: JsonValue
) -> None:
    try:
        normalize_value(data_type, is_multi_value, default)
    except ValueError as error:
        raise HTTPException(
            status_code=422, detail=f"Default value is invalid: {error}"
        ) from None


def list_attribute_types(
    asset_type_id: int, db: Session, *, include_inactive: bool
) -> AssetAttributeTypePageResponse:
    read_asset_type(asset_type_id, db)
    statement = select(AssetAttributeType).where(
        AssetAttributeType.asset_type_id == asset_type_id
    )
    if not include_inactive:
        statement = statement.where(AssetAttributeType.is_active.is_(True))
    items = db.scalars(
        statement.order_by(
            AssetAttributeType.sort_order,
            AssetAttributeType.name,
            AssetAttributeType.id,
        )
    ).all()
    return AssetAttributeTypePageResponse(
        items=[AssetAttributeTypeRead.model_validate(item) for item in items],
        total=len(items),
    )


def read_attribute_type(attribute_type_id: int, db: Session) -> AssetAttributeType:
    attribute_type = db.get(AssetAttributeType, attribute_type_id)
    if attribute_type is None:
        raise HTTPException(status_code=404, detail="Attribute type not found")
    return attribute_type


def create_attribute_type(
    asset_type_id: int,
    data: AssetAttributeTypeCreate,
    db: Session,
    current_user: User,
) -> AssetAttributeType:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    _require_role(current_user, ASSET_TYPE_MANAGER_ROLES, MANAGE_DEFINITIONS)
    asset_type = db.get(AssetType, asset_type_id)
    if asset_type is None:
        raise HTTPException(status_code=404, detail="Asset type not found")
    if db.scalar(
        select(AssetAttributeType.id).where(
            AssetAttributeType.asset_type_id == asset_type_id,
            AssetAttributeType.code == data.code,
        )
    ):
        raise HTTPException(
            status_code=409, detail="Attribute code already exists for this asset type"
        )
    _validate_default(data.data_type, data.is_multi_value, data.default_value)
    attribute_type = AssetAttributeType(
        asset_type_id=asset_type_id, **data.model_dump()
    )
    db.add(attribute_type)
    return _commit(db, attribute_type, "Attribute type could not be saved")


def _has_values(attribute_type_id: int, db: Session) -> bool:
    return (
        db.scalar(
            select(AssetAttributeValue.id)
            .where(AssetAttributeValue.attribute_type_id == attribute_type_id)
            .limit(1)
        )
        is not None
    )


def update_attribute_type(
    attribute_type_id: int,
    data: AssetAttributeTypeUpdate,
    db: Session,
    current_user: User,
) -> AssetAttributeType:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    _require_role(current_user, ASSET_TYPE_MANAGER_ROLES, MANAGE_DEFINITIONS)
    attribute_type = read_attribute_type(attribute_type_id, db)
    values = data.model_dump(exclude_unset=True)
    _reject_nulls(values, NON_NULLABLE_FIELDS)
    if any(
        field in values and values[field] != getattr(attribute_type, field)
        for field in FROZEN_WHEN_USED
    ) and _has_values(attribute_type_id, db):
        raise HTTPException(
            status_code=409,
            detail="Data type and multi-value cannot change while values exist",
        )
    _validate_default(
        values.get("data_type", attribute_type.data_type),
        values.get("is_multi_value", attribute_type.is_multi_value),
        values.get("default_value", attribute_type.default_value),
    )
    for field, value in values.items():
        setattr(attribute_type, field, value)
    return _commit(db, attribute_type, "Attribute type could not be saved")


def deactivate_attribute_type(
    attribute_type_id: int, db: Session, current_user: User
) -> AssetAttributeType:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    _require_role(current_user, ASSET_TYPE_MANAGER_ROLES, MANAGE_DEFINITIONS)
    attribute_type = read_attribute_type(attribute_type_id, db)
    attribute_type.is_active = False
    return _commit(db, attribute_type, "Attribute type could not be saved")


# Values


def _active_definitions(asset: Asset, db: Session) -> list[AssetAttributeType]:
    # Transaction-local definitions preserve the same active/type validation without per-column reads.
    batch = current_batch(db, asset.source_system_id)
    if batch is not None and asset.asset_type_id in batch.definitions:
        return batch.definitions[asset.asset_type_id]
    return list(
        db.scalars(
            select(AssetAttributeType)
            .where(
                AssetAttributeType.asset_type_id == asset.asset_type_id,
                AssetAttributeType.is_active.is_(True),
            )
            .order_by(
                AssetAttributeType.sort_order,
                AssetAttributeType.name,
                AssetAttributeType.id,
            )
        ).all()
    )


def build_attributes_for_assets(
    assets: list[Asset], db: Session
) -> dict[int, AssetAttributes]:
    if not assets:
        return {}

    asset_ids = [asset.id for asset in assets]
    asset_type_ids = {asset.asset_type_id for asset in assets}
    definitions = list(
        db.scalars(
            select(AssetAttributeType)
            .where(
                AssetAttributeType.asset_type_id.in_(asset_type_ids),
                AssetAttributeType.is_active.is_(True),
            )
            .order_by(
                AssetAttributeType.sort_order,
                AssetAttributeType.name,
                AssetAttributeType.id,
            )
        ).all()
    )
    definitions_by_type: dict[int, list[AssetAttributeType]] = {}
    for definition in definitions:
        definitions_by_type.setdefault(definition.asset_type_id, []).append(definition)

    rows_by_asset_type: dict[tuple[int, int], list[AssetAttributeValue]] = {}
    for row in db.scalars(
        select(AssetAttributeValue)
        .where(AssetAttributeValue.asset_id.in_(asset_ids))
        .order_by(AssetAttributeValue.attribute_type_id, AssetAttributeValue.position)
    ).all():
        rows_by_asset_type.setdefault((row.asset_id, row.attribute_type_id), []).append(
            row
        )

    result: dict[int, AssetAttributes] = {}
    for asset in assets:
        asset_definitions = definitions_by_type.get(asset.asset_type_id, [])
        items = []
        missing = []
        for definition in asset_definitions:
            rows = rows_by_asset_type.get((asset.id, definition.id), [])
            items.append(
                AssetAttributeRead(
                    attribute_type=AssetAttributeTypeRead.model_validate(definition),
                    value=read_value(
                        definition.data_type, definition.is_multi_value, rows
                    ),
                )
            )
            if definition.is_required and not rows:
                missing.append(definition.code)
        result[asset.id] = AssetAttributes(items=items, missing_required_codes=missing)
    return result


def build_attributes(asset: Asset, db: Session) -> AssetAttributes:
    return build_attributes_for_assets([asset], db)[asset.id]


def read_asset_attributes(asset_id: int, db: Session) -> AssetAttributes:
    return build_attributes(read_asset(asset_id, db), db)


def apply_attribute_values(
    asset: Asset,
    values: dict[str, JsonValue],
    db: Session,
    *,
    on_change: Callable[[int], None] | None = None,
) -> bool:
    """Validate every value first, then replace the ones that changed.

    Does not commit or check roles; callers own both. Returns whether anything
    changed so that repeated identical writes leave the Asset untouched.
    """
    definitions = {item.code: item for item in _active_definitions(asset, db)}
    unknown = sorted(set(values) - set(definitions))
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown or inactive attributes: {', '.join(unknown)}",
        )
    existing: dict[int, list[AssetAttributeValue]] = {}
    batch = current_batch(db, asset.source_system_id)
    if batch is not None and asset.id in batch.values:
        for row in batch.values[asset.id]:
            existing.setdefault(row.attribute_type_id, []).append(row)
    elif asset.id is not None:
        for row in db.scalars(
            select(AssetAttributeValue)
            .where(AssetAttributeValue.asset_id == asset.id)
            .order_by(
                AssetAttributeValue.attribute_type_id, AssetAttributeValue.position
            )
        ).all():
            existing.setdefault(row.attribute_type_id, []).append(row)
    replacements: list[tuple[AssetAttributeType, list[AssetAttributeValue]]] = []
    for code, raw in values.items():
        definition = definitions[code]
        try:
            normalized = normalize_value(
                definition.data_type, definition.is_multi_value, raw
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail=f"{code} {error}") from None
        if not normalized and definition.is_required:
            raise HTTPException(status_code=422, detail=f"{code} is required")
        rows = make_rows(
            definition.id, asset.asset_type_id, definition.data_type, normalized
        )
        current = existing.get(definition.id, [])
        if _wire(definition, rows) != _wire(definition, current):
            replacements.append((definition, rows))
    if replacements:
        stage_existing(db, asset)
    for definition, rows in replacements:
        if existing.get(definition.id):
            # New values have nothing to remove; avoiding an empty DELETE also avoids cross-Asset InnoDB gap locks.
            db.execute(
                delete(AssetAttributeValue)
                .where(
                    AssetAttributeValue.asset_id == asset.id,
                    AssetAttributeValue.attribute_type_id == definition.id,
                )
                .execution_options(asset_history_values=asset.id)
            )
        for row in rows:
            row.asset_id = asset.id
            db.add(row)
    if replacements:
        if batch is not None and asset.id in batch.values:
            replaced = {definition.id for definition, _ in replacements}
            updated_values = [
                row
                for rows in existing.values()
                for row in rows
                if row.attribute_type_id not in replaced
            ] + [row for _, rows in replacements for row in rows]
            batch.replace_values(asset.id, updated_values)
        asset.metadata_updated_at = _utcnow()
    if on_change is not None:
        on_change(len(replacements))
    return bool(replacements)


def _wire(definition: AssetAttributeType, rows: list[AssetAttributeValue]) -> object:
    return read_value(definition.data_type, definition.is_multi_value, rows)


def set_attribute_values(
    asset_id: int,
    values: dict[str, JsonValue],
    db: Session,
    current_user: User,
) -> AssetAttributes:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    asset = read_asset(asset_id, db, lock=True)
    require_asset_management(db, current_user, asset)
    require_resource_contribution(db, current_user, asset)
    apply_attribute_values(asset, values, db)
    _commit(db, asset, "Attribute values could not be saved")
    return build_attributes(asset, db)
