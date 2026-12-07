"""Verify the confidentiality contract without substituting SQLite for MySQL."""

from unittest.mock import MagicMock

import pytest
from sqlalchemy.engine import Connection
from sqlalchemy.orm import configure_mappers

from app.classifications.definitions import (
    CLASSIFICATIONS,
    ClassificationTargetType,
    validate_definition,
)
from app.classifications.model import Classification, ClassificationAssignment
from app.classifications.reference_data import initialize_classifications
from app.core.database.base import Base


def test_fixed_vocabulary_and_model_registration() -> None:
    # Public is an explicit designation; absence has no default reference value.
    configure_mappers()
    assert [(item.code, item.name, item.rank) for item in CLASSIFICATIONS] == [
        ("PUBLIC", "Public", 1),
        ("INTERNAL", "Internal", 2),
        ("CONFIDENTIAL", "Confidential", 3),
        ("HIGHLY_CONFIDENTIAL", "Highly Confidential", 4),
    ]
    for model in (Classification, ClassificationAssignment):
        assert Base.metadata.tables[model.__tablename__] is model.__table__
        assert list(model.__table__.columns.keys())[-2:] == ["created_at", "updated_at"]
        row = model()
        assert row.created_at is not None and row.updated_at is not None
    assert (
        ClassificationAssignment.__mapper__.version_id_col
        is ClassificationAssignment.__table__.c.row_version
    )


@pytest.mark.parametrize(
    "code,name,rank",
    [
        ("SECRET", "Secret", 5),
        ("PUBLIC", "Public", 4),
        ("public", "Public", 1),
        ("PUBLIC", "Renamed", 1),
    ],
)
def test_arbitrary_definitions_are_invalid(code: str, name: str, rank: int) -> None:
    # Neither new levels nor relabeling or reordering can alter enterprise priorities.
    with pytest.raises(ValueError, match="four fixed"):
        validate_definition(code, name, rank)


@pytest.mark.parametrize(
    "value", ["business_term", "DATA_ASSET ", "data_asset", "UNKNOWN"]
)
def test_invalid_target_type(value: str) -> None:
    # Classification targets deliberately differ from the broader Tag registry.
    with pytest.raises(ValueError):
        ClassificationAssignment(target_type=value)


@pytest.mark.parametrize("value", [0, -1, True])
def test_invalid_target_id(value: int) -> None:
    # Unallocated identifiers cannot represent direct classification targets.
    with pytest.raises(ValueError, match="positive"):
        ClassificationAssignment(target_id=value)


def test_reference_conflicts_fail_before_any_insert() -> None:
    # Historical or imported conflicts require operator attention instead of silent repair.
    connection = MagicMock(spec=Connection)
    connection.execute.return_value.mappings.return_value.all.return_value = [
        {"code": "PUBLIC", "name": "Public", "rank": 4},
    ]
    with pytest.raises(RuntimeError, match="Conflicting confidentiality"):
        initialize_classifications(connection)
    assert connection.execute.call_count == 1


def test_duplicate_reference_rows_fail_clearly() -> None:
    # Also diagnose damaged historical schemas where unique indexes were absent.
    connection = MagicMock(spec=Connection)
    connection.execute.return_value.mappings.return_value.all.return_value = [
        {"code": "PUBLIC", "name": "Public", "rank": 1},
    ] * 2
    with pytest.raises(RuntimeError, match="Duplicate confidentiality"):
        initialize_classifications(connection)


def test_supported_targets_are_closed() -> None:
    # Asset subtypes use the existing hierarchy, while Terms are not classification targets.
    assert {item.value for item in ClassificationTargetType} == {
        "DATA_ASSET",
        "CRITICAL_DATA_ELEMENT",
        "DATA_PRODUCT",
        "TAG",
    }
