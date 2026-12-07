"""Verify type labels and cardinality projection without database access."""

import pytest

from app.logical_data_models.diagram_service import _cardinality, _display_type
from app.logical_data_models.model import LogicalRelationshipCardinality


@pytest.mark.parametrize(
    ("declared_type", "length", "precision", "scale", "expected"),
    [
        ("VARCHAR", 32, None, None, "VARCHAR(32)"),
        ("DECIMAL", None, 12, 4, "DECIMAL(12,4)"),
        ("DECIMAL(12,4)", None, 12, 4, "DECIMAL(12,4)"),
        ("CUSTOM_IDENTIFIER", None, None, None, "CUSTOM_IDENTIFIER"),
        (None, 24, None, None, None),
    ],
)
def test_display_type_preserves_declared_type_without_inference(
    declared_type: str | None,
    length: int | None,
    precision: int | None,
    scale: int | None,
    expected: str | None,
) -> None:
    assert _display_type(declared_type, length, precision, scale) == expected


@pytest.mark.parametrize(
    ("value", "minimum", "maximum", "maximum_is_unbounded"),
    [
        ("ZERO_OR_ONE", 0, 1, False),
        ("EXACTLY_ONE", 1, 1, False),
        ("ZERO_OR_MANY", 0, None, True),
        ("ONE_OR_MANY", 1, None, True),
        ("MANY", None, None, False),
    ],
)
def test_cardinality_projection_keeps_stored_form_and_bounds(
    value: LogicalRelationshipCardinality,
    minimum: int | None,
    maximum: int | None,
    maximum_is_unbounded: bool,
) -> None:
    cardinality = _cardinality(value)
    assert cardinality is not None
    assert cardinality.value == value
    assert cardinality.minimum == minimum
    assert cardinality.maximum == maximum
    assert cardinality.maximum_is_unbounded is maximum_is_unbounded


def test_unspecified_cardinality_remains_unknown() -> None:
    assert _cardinality("UNSPECIFIED") is None
