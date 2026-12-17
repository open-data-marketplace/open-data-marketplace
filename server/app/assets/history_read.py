"""Catalogue-safe field comparisons for a single Asset."""

from datetime import UTC, datetime, timedelta
from typing import Literal, cast

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.assets.history_model import AssetHistory
from app.assets.service import read_asset
from app.source_systems.access import can_operate_source_system
from app.source_systems.scan_history_model import ScanOperation
from app.users.model import User

HistorySource = Literal["scan", "user", "system", "api", "publication"]

# Combine provider mirrors with their technical fields, keeping curated and source text distinct.
FIELDS = {
    "/asset/description": "Definition",
    "/asset/name": "Name",
    "/asset/display_name": "Display name",
    "/asset/status": "Status",
    "/asset/data_owner_id": "Data owner ID",
    "/asset/effective_data_domain_id": "Effective domain ID",
    "/asset/assignment_mode": "Assignment mode",
    "/asset/scan_eligible": "Scan eligibility",
    "/asset/asset_type_id": "Asset type ID",
    "/asset/external_qualified_name": "Qualified name",
    "/asset/metadata_json/_source_sync/source_description": "Source comment",
    "/asset/metadata_json/_source_sync/field_ownership/description": "Definition ownership",
}
for code in (
    "data_type",
    "native_type",
    "nullable",
    "precision",
    "scale",
    "length",
    "table_type",
    "view_type",
):
    for prefix in (
        "/attributes/",
        "/asset/metadata_json/_source_sync/attributes/",
        "/asset/metadata_json/_source_sync/properties/",
    ):
        FIELDS[prefix + code] = (
            "Nullability" if code == "nullable" else code.replace("_", " ").capitalize()
        )
for code in ("table_comment", "column_comment", "comment", "description"):
    FIELDS["/asset/metadata_json/_source_sync/properties/" + code] = "Source comment"
for phase in ("catalogs", "schemata", "tables", "columns", "views"):
    FIELDS[f"/asset/metadata_json/_databricks_sql/{phase}/comment"] = (
        "SQL source comment"
    )
FIELDS["/asset/metadata_json/_databricks_sql/columns/data_type"] = "SQL data type"
FIELDS["/asset/metadata_json/_databricks_sql/columns/full_data_type"] = (
    "SQL native type"
)


class AssetFieldChange(BaseModel):
    # Display scalar values only. Arbitrary provider objects stay private.
    field: str
    previous: str | None
    current: str | None


class AssetRevision(BaseModel):
    revision: int
    recorded_at: datetime
    source: HistorySource
    actor: str
    run_id: int | None
    operation_id: int | None
    changes: list[AssetFieldChange]


class AssetHistoryPage(BaseModel):
    items: list[AssetRevision]
    fields: list[str]
    more: bool


def display(value: object, field: str) -> str | None:
    # Meaningful false and zero values must survive comparison.
    if isinstance(value, bool):
        if field == "Nullability":
            return "Nullable" if value else "Required"
        return "Yes" if value else "No"
    return str(value) if isinstance(value, (str, int, float)) else None


def changes(delta: dict[str, object]) -> list[AssetFieldChange]:
    # Equivalent facts can occur in typed attributes and provider evidence in one revision.
    items: list[AssetFieldChange] = []
    for path, pair in delta.items():
        field = FIELDS.get(path)
        if not field or not isinstance(pair, dict):
            continue
        change = AssetFieldChange(
            field=field,
            previous=display(pair.get("old"), field),
            current=display(pair.get("new"), field),
        )
        if change not in items:
            items.append(change)
    return items


def history_page(
    db: Session,
    actor: User,
    asset_id: int,
    field: str | None,
    source: HistorySource | None,
    days: int | None,
    before: int | None,
) -> AssetHistoryPage:
    # Apply the same authenticated catalogue lookup as other Asset tabs.
    asset = read_asset(asset_id, db)
    if asset.asset_type.code not in {
        "catalog",
        "database",
        "schema",
        "table",
        "view",
        "column",
    }:
        raise HTTPException(422, "History is unavailable for this Asset type")
    system = asset.source_system
    allowed = system is not None and can_operate_source_system(db, actor, system)
    query = (
        select(
            AssetHistory.revision_number,
            AssetHistory.created_at,
            AssetHistory.change_source,
            AssetHistory.actor_kind,
            AssetHistory.scan_run_id,
            AssetHistory.changed_fields_json,
            User.firstname,
            User.lastname,
            User.username,
            ScanOperation.id,
        )
        .outerjoin(User, User.id == AssetHistory.user_id)
        .outerjoin(
            ScanOperation,
            (ScanOperation.run_id == AssetHistory.scan_run_id)
            & (ScanOperation.source_system_id == asset.source_system_id),
        )
        .where(AssetHistory.asset_id == asset_id)
    )
    # Filter complete revisions before paging so concurrent newer scans cannot shift the next page.
    if field:
        paths = [path for path, label in FIELDS.items() if label == field]
        if not paths:
            raise HTTPException(422, "Unknown history field")
        query = query.where(
            or_(
                *(
                    func.jsonb_exists(AssetHistory.changed_fields_json, path)
                    for path in paths
                )
            )
        )
    if source:
        query = query.where(AssetHistory.change_source == source)
    if days:
        query = query.where(
            AssetHistory.created_at
            >= datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days)
        )
    if before:
        query = query.where(AssetHistory.revision_number < before)
    rows = db.execute(
        query.order_by(AssetHistory.revision_number.desc()).limit(21)
    ).all()
    items = []
    for (
        revision,
        stamp,
        channel,
        kind,
        run,
        delta,
        first,
        last,
        username,
        operation,
    ) in rows[:20]:
        # Deleted accounts and detached Sources retain honest fallback labels.
        name = (
            " ".join(part for part in (first, last) if part)
            or username
            or kind.capitalize()
        )
        if channel == "scan":
            name = f"{system.name} scan" if system else "Metadata scan"
        items.append(
            AssetRevision(
                revision=revision,
                recorded_at=stamp.replace(tzinfo=UTC),
                source=cast(HistorySource, channel),
                actor=name,
                run_id=run,
                operation_id=operation if allowed else None,
                changes=changes(delta),
            )
        )
    return AssetHistoryPage(
        items=items, fields=sorted(set(FIELDS.values())), more=len(rows) > 20
    )
