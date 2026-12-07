from datetime import date, datetime
from decimal import Decimal

import pytest

from app.assets.attribute_values import (
    InvalidAttributeValue,
    make_rows,
    normalize_value,
    read_value,
    serialize_value,
)


@pytest.mark.parametrize(
    ("data_type", "multiple", "raw", "expected"),
    [
        ("string", False, "abc", "abc"),
        ("text", False, "long text", "long text"),
        ("integer", False, 0, 0),
        ("decimal", False, "12.500", "12.5"),
        ("boolean", False, False, False),
        ("date", False, "2026-10-14", "2026-10-14"),
        ("datetime", False, "2026-10-14T14:00:00+02:00", "2026-10-14T12:00:00"),
        ("json", False, {"a": [1, None]}, {"a": [1, None]}),
        ("json", False, [1, 2], [1, 2]),
        ("decimal", True, ["2.00", "1.50"], ["2", "1.5"]),
        ("boolean", True, [False, True], [False, True]),
        ("string", False, None, None),
        ("string", True, [], []),
    ],
)
def test_proposed_values_use_the_stored_attribute_wire_contract(
    data_type, multiple, raw, expected
) -> None:
    # Scan comparisons preserve typed serialization, ordered multi-values and explicit clearing without creating ORM rows.
    normalized = normalize_value(data_type, multiple, raw)
    assert serialize_value(multiple, normalized) == expected
    assert (
        read_value(data_type, multiple, make_rows(7, 3, data_type, normalized))
        == expected
    )


@pytest.mark.parametrize(
    ("data_type", "raw", "expected"),
    [
        ("string", "abc", "abc"),
        ("text", "long text", "long text"),
        ("integer", 12, 12),
        ("decimal", "12.50", Decimal("12.50")),
        ("decimal", 3, Decimal(3)),
        ("decimal", 0.1, Decimal("0.1")),
        ("boolean", False, False),
        ("date", "2026-10-14", date(2026, 10, 14)),
        (
            "datetime",
            "2026-10-14T12:00:00",
            datetime.fromisoformat("2026-10-14T12:00:00"),
        ),
        (
            "datetime",
            "2026-10-14T14:00:00+02:00",
            datetime.fromisoformat("2026-10-14T12:00:00"),
        ),
        ("json", {"a": [1, None]}, {"a": [1, None]}),
        ("json", [1, 2], [1, 2]),
    ],
)
def test_valid_values_are_coerced(data_type, raw, expected) -> None:
    assert normalize_value(data_type, False, raw) == [expected]


@pytest.mark.parametrize(
    ("data_type", "raw"),
    [
        ("string", 1),
        ("string", "x" * 1001),
        ("text", 1),
        ("integer", "1"),
        ("integer", True),
        ("integer", 1.5),
        ("integer", 2**63),
        ("decimal", True),
        ("decimal", "abc"),
        ("decimal", "NaN"),
        ("decimal", "1.12345678901"),
        ("decimal", "1" + "0" * 28),
        ("boolean", 1),
        ("boolean", "true"),
        ("date", "14/10/2026"),
        ("date", 20261014),
        ("datetime", "yesterday"),
        ("datetime", 5),
    ],
)
def test_values_that_do_not_match_the_data_type_are_rejected(data_type, raw) -> None:
    with pytest.raises(InvalidAttributeValue):
        normalize_value(data_type, False, raw)


def test_null_clears_and_multi_values_are_lists() -> None:
    assert normalize_value("string", False, None) == []
    assert normalize_value("string", True, []) == []
    assert normalize_value("integer", True, [1, 2]) == [1, 2]
    for invalid in ("a", [1, None], [1, "2"]):
        with pytest.raises(InvalidAttributeValue):
            normalize_value("integer", True, invalid)
    with pytest.raises(InvalidAttributeValue):
        normalize_value("string", True, ["x"] * 101)
    with pytest.raises(InvalidAttributeValue):
        normalize_value("json", True, {"not": "a list"})


def test_rows_populate_only_the_column_for_the_data_type() -> None:
    rows = make_rows(7, 3, "decimal", [Decimal("1.5"), Decimal(2)])
    assert [(row.position, row.value_decimal) for row in rows] == [
        (0, Decimal("1.5")),
        (1, Decimal(2)),
    ]
    assert all(row.asset_type_id == 3 and row.data_type == "decimal" for row in rows)
    assert all(row.value_string is None and row.value_json is None for row in rows)


def test_read_value_is_json_friendly() -> None:
    decimals = make_rows(1, 3, "decimal", [Decimal("100.0000000000")])
    assert read_value("decimal", False, decimals) == "100"
    dates = make_rows(1, 3, "date", [date(2026, 10, 14)])
    assert read_value("date", False, dates) == "2026-10-14"
    assert read_value("string", False, []) is None
    assert read_value("string", True, []) == []
    strings = make_rows(1, 3, "string", ["a", "b"])
    assert read_value("string", True, strings) == ["a", "b"]
    assert read_value("string", False, strings) == "a"
