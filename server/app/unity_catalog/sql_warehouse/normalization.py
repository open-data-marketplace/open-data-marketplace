"""Fill unavailable typed metadata without replacing valid REST or steward values."""

from pydantic import JsonValue
from sqlalchemy.orm import Session

from app.assets.attribute_service import build_attributes
from app.assets.history_service import stage_existing
from app.assets.model import Asset
from app.assets.source_sync_service import upsert_asset_attributes


def column_values(row: dict[str, str | None]) -> dict[str, JsonValue]:
    # Information schema reports precise SQL types and numeric facts independently of REST placeholders.
    result: dict[str, JsonValue] = {}
    if row.get("data_type"):
        result["data_type"] = row["data_type"]
    if row.get("full_data_type"):
        result["native_type"] = row["full_data_type"]
    if row.get("is_nullable") in {"YES", "NO"}:
        result["nullable"] = row["is_nullable"] == "YES"
    for source, target in [
        ("numeric_precision", "precision"),
        ("numeric_scale", "scale"),
    ]:
        value = row.get(source)
        if value is not None and value.isdecimal():
            result[target] = int(value)
    return result


def fill_missing(
    db: Session, asset: Asset, phase: str, row: dict[str, str | None]
) -> bool:
    # Shared attribute services validate values; explicit existing values, including zero/false, always win.
    changed = False
    if phase == "columns":
        definitions = build_attributes(asset, db).items
        proposed = column_values(row)
        missing = {
            item.attribute_type.code: proposed[item.attribute_type.code]
            for item in definitions
            if item.value is None and item.attribute_type.code in proposed
        }
        if missing:
            changed = upsert_asset_attributes(db, asset, missing)
    owner = (asset.metadata_json or {}).get("_source_sync")
    if not isinstance(owner, dict):
        return changed
    fields = owner.get("field_ownership")
    fields = fields if isinstance(fields, dict) else {}
    comment = row.get("comment")
    if not asset.description and comment and fields.get("description") != "steward":
        stage_existing(db, asset)
        asset.description = comment
        metadata = dict(asset.metadata_json or {})
        metadata["_source_sync"] = {
            **owner,
            "field_ownership": {**fields, "description": "sql"},
        }
        asset.metadata_json = metadata
        return True
    return changed
