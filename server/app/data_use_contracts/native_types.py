"""Reviewed physical-to-ODCS primitive type mappings, with no guessed fallback types."""

import re
from collections.abc import Iterable, Iterator
from itertools import batched

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetAttributeType, AssetAttributeValue
from app.data_use_contracts.policy_validation_errors import invalid

# Bound SQL parameters for wide contracts, including repeated columns across Product bindings.
METADATA_BATCH_SIZE = 500
type ColumnAttributes = dict[int, list[tuple[str, AssetAttributeValue]]]


def asset_batches(ids: Iterable[int]) -> Iterator[tuple[int, ...]]:
    # Preserve first occurrence while reading each distinct catalogue identity once per pass.
    return batched(dict.fromkeys(ids), METADATA_BATCH_SIZE)


def load_columns(db: Session, ids: Iterable[int]) -> dict[int, Asset]:
    # Policies carry IDs rather than loaded Assets. Keep the usual catalogue visibility checks.
    return {
        column.id: column
        for batch in asset_batches(ids)
        for column in db.scalars(select(Asset).where(Asset.id.in_(batch)))
    }


def load_column_attributes(db: Session, ids: Iterable[int]) -> ColumnAttributes:
    # Preserve every position until the caller reaches this column in document order.
    grouped: ColumnAttributes = {}
    for batch in asset_batches(ids):
        rows = db.execute(
            select(AssetAttributeType.code, AssetAttributeValue)
            .join(
                AssetAttributeValue,
                AssetAttributeValue.attribute_type_id == AssetAttributeType.id,
            )
            .where(
                AssetAttributeValue.asset_id.in_(batch),
                AssetAttributeType.code.in_({"native_type", "data_type", "nullable"}),
            )
        )
        for code, value in rows:
            grouped.setdefault(value.asset_id, []).append((code, value))
    return grouped


def column_metadata(db: Session, column: Asset) -> tuple[str, str, bool | None]:
    # Standalone seed checks use the same interpretation as a full contract.
    return resolve_column_metadata(column, load_column_attributes(db, [column.id]))


def resolve_column_metadata(
    column: Asset, grouped: ColumnAttributes
) -> tuple[str, str, bool | None]:
    # Typed discovered attributes take precedence over explicitly stored fallback metadata.
    rows = grouped.get(column.id, [])
    attributes = dict(rows)
    if len(rows) != len(attributes):
        raise invalid(
            "PROPERTY_METADATA",
            f"assets/{column.id}",
            "Physical type and nullability require one unambiguous value each",
        )
    metadata = column.metadata_json or {}
    native = next(
        (
            attributes[key].value_string or attributes[key].value_text
            for key in ("native_type", "data_type")
            if key in attributes
        ),
        None,
    )
    native = native or metadata.get("native_type") or metadata.get("data_type")
    if not isinstance(native, str) or not native.strip():
        raise invalid(
            "PROPERTY_TYPE",
            f"assets/{column.id}",
            "Discover the column's physical type before submission",
        )
    match = re.match(r"^[A-Za-z][A-Za-z0-9_]*", native.strip())
    base = match.group().lower() if match else ""
    logical = next(
        (
            kind
            for kind, types in {
                "string": {
                    "string",
                    "varchar",
                    "char",
                    "text",
                    "tinytext",
                    "mediumtext",
                    "longtext",
                    "uuid",
                },
                "integer": {
                    "int",
                    "integer",
                    "bigint",
                    "smallint",
                    "tinyint",
                    "mediumint",
                    "long",
                    "short",
                    "byte",
                },
                "number": {"float", "double", "real", "decimal", "numeric"},
                "boolean": {"boolean", "bool"},
                "date": {"date"},
                "timestamp": {"timestamp", "timestamp_ntz", "datetime"},
                "time": {"time"},
            }.items()
            if base in types
        ),
        None,
    )
    if logical is None:
        raise invalid(
            "PROPERTY_TYPE",
            f"assets/{column.id}",
            "Unsupported physical type; add a reviewed ODCS type mapping before submission",
        )
    nullable = (
        attributes["nullable"].value_boolean
        if "nullable" in attributes
        else metadata.get("nullable")
    )
    if nullable is not None and not isinstance(nullable, bool):
        raise invalid(
            "PROPERTY_NULLABILITY",
            f"assets/{column.id}",
            "Nullable metadata must be a validated boolean",
        )
    return native, logical, nullable
