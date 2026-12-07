"""Typed coercion for asset attribute values (pure; no database access).

The attribute type's `data_type` selects exactly one `value_*` column. Wire
formats: decimals as numbers or decimal strings (returned as strings, so no
precision is lost), dates and datetimes as ISO 8601 strings (datetimes are
stored and returned as naive UTC), JSON as any non-null JSON value.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import JsonValue

from app.assets.model import AssetAttributeValue, AttributeDataType

VALUE_COLUMNS: dict[AttributeDataType, str] = {
    "string": "value_string",
    "text": "value_text",
    "integer": "value_integer",
    "decimal": "value_decimal",
    "boolean": "value_boolean",
    "date": "value_date",
    "datetime": "value_datetime",
    "json": "value_json",
}
MAX_STRING_LENGTH = 1000
MAX_TEXT_BYTES = 65535
MAX_MULTI_VALUES = 100
INTEGER_BOUND = 2**63
DECIMAL_SCALE = 10
DECIMAL_INTEGER_DIGITS = 28


class InvalidAttributeValue(ValueError):
    """A value that does not fit the attribute type's data type."""


def _coerce_decimal(raw: Any) -> Decimal:
    if isinstance(raw, bool) or not isinstance(raw, int | float | str):
        raise InvalidAttributeValue("must be a number or decimal string")
    try:
        value = Decimal(raw if isinstance(raw, str | int) else repr(raw))
    except InvalidOperation:
        raise InvalidAttributeValue("must be a valid decimal") from None
    if not value.is_finite():
        raise InvalidAttributeValue("must be a finite decimal")
    parts = value.normalize().as_tuple()
    digits, exponent = parts.digits, int(parts.exponent)
    if max(-exponent, 0) > DECIMAL_SCALE:
        raise InvalidAttributeValue(f"must have at most {DECIMAL_SCALE} decimal places")
    if max(len(digits) + exponent, 0) > DECIMAL_INTEGER_DIGITS:
        raise InvalidAttributeValue(
            f"must have at most {DECIMAL_INTEGER_DIGITS} integer digits"
        )
    return value


def _coerce_datetime(raw: Any) -> datetime:
    if not isinstance(raw, str):
        raise InvalidAttributeValue("must be an ISO 8601 datetime string")
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        raise InvalidAttributeValue("must be an ISO 8601 datetime string") from None
    if value.tzinfo is not None:
        value = value.astimezone(UTC).replace(tzinfo=None)
    return value


def coerce_scalar(data_type: AttributeDataType, raw: Any) -> Any:
    """Return the storable value for one item, or raise ValueError."""
    if raw is None:
        raise InvalidAttributeValue("must not be null")
    if data_type == "string":
        if not isinstance(raw, str) or len(raw) > MAX_STRING_LENGTH:
            raise InvalidAttributeValue(
                f"must be a string of at most {MAX_STRING_LENGTH} characters"
            )
        return raw
    if data_type == "text":
        if not isinstance(raw, str) or len(raw.encode()) > MAX_TEXT_BYTES:
            raise InvalidAttributeValue(
                f"must be text of at most {MAX_TEXT_BYTES} bytes"
            )
        return raw
    if data_type == "integer":
        if (
            isinstance(raw, bool)
            or not isinstance(raw, int)
            or abs(raw) >= INTEGER_BOUND
        ):
            raise InvalidAttributeValue("must be a 64-bit integer")
        return raw
    if data_type == "decimal":
        return _coerce_decimal(raw)
    if data_type == "boolean":
        if not isinstance(raw, bool):
            raise InvalidAttributeValue("must be a boolean")
        return raw
    if data_type == "date":
        try:
            return date.fromisoformat(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise InvalidAttributeValue(
                "must be an ISO 8601 date (YYYY-MM-DD)"
            ) from None
    if data_type == "datetime":
        return _coerce_datetime(raw)
    return raw  # json: any non-null JSON value


def normalize_value(
    data_type: AttributeDataType, is_multi_value: bool, raw: Any
) -> list[Any]:
    """Validate a wire value; null or an empty list yields [] (no value)."""
    if raw is None:
        return []
    if is_multi_value:
        if not isinstance(raw, list):
            raise InvalidAttributeValue("must be a list")
        if len(raw) > MAX_MULTI_VALUES:
            raise InvalidAttributeValue(f"must have at most {MAX_MULTI_VALUES} values")
        return [coerce_scalar(data_type, item) for item in raw]
    return [coerce_scalar(data_type, raw)]


def make_rows(
    attribute_type_id: int,
    asset_type_id: int,
    data_type: AttributeDataType,
    values: list[Any],
) -> list[AssetAttributeValue]:
    column = VALUE_COLUMNS[data_type]
    return [
        AssetAttributeValue(
            attribute_type_id=attribute_type_id,
            asset_type_id=asset_type_id,
            data_type=data_type,
            position=position,
            **{column: value},
        )
        for position, value in enumerate(values)
    ]


def _serialize(value: Any) -> JsonValue:
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, date | datetime):
        return value.isoformat()
    return value


def read_value(
    data_type: AttributeDataType,
    is_multi_value: bool,
    rows: list[AssetAttributeValue],
) -> JsonValue:
    """Wire value for stored rows: a list when multi-valued, else a scalar or null."""
    column = VALUE_COLUMNS[data_type]
    return serialize_value(is_multi_value, [getattr(row, column) for row in rows])


def serialize_value(is_multi_value: bool, values: Sequence[object]) -> JsonValue:
    # Proposed and stored attributes share wire equality without allocating database rows for a comparison.
    serialized = [_serialize(value) for value in values]
    if is_multi_value:
        return serialized
    return serialized[0] if serialized else None
