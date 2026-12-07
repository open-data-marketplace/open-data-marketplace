"""Validate shared Tag rules without requiring a database."""

import pytest
from sqlalchemy import BigInteger, Integer
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from app.core.database.base import Base
from app.tags.entity_types import SUPPORTED_ENTITY_TYPES
from app.tags.models import Tag, TagAssignment


def test_tag_pattern_checks_use_deterministic_collation() -> None:
    # PostgreSQL pattern validation must not inherit case-insensitive ICU collation.
    ddl = str(CreateTable(Tag.__table__).compile(dialect=postgresql.dialect()))
    assert 'REGEXP_LIKE(slug COLLATE "C",' in ddl
    assert 'REGEXP_LIKE(color COLLATE "C",' in ddl


@pytest.mark.parametrize("color", [None, "#000000", "#ffffff", "#AB12cD"])
def test_tag_normalization_and_timestamps(color: str | None) -> None:
    # Equivalent identifiers normalize while display names retain their casing.
    tag = Tag(name="  Customer data  ", slug=" Customer__DATA ", color=color)
    assert tag.name == "Customer data"
    assert tag.slug == "customer-data"
    assert tag.color == (color.lower() if color else None)
    assert tag.created_at == tag.updated_at
    tag.slug = "New  Tag"
    assert tag.slug == "new-tag"


@pytest.mark.parametrize(
    "field,value",
    [
        ("name", ""),
        ("name", "  "),
        ("name", "x" * 101),
        ("slug", ""),
        ("slug", "-bad"),
        ("slug", "bad-"),
        ("slug", "a/b"),
        ("slug", "é"),
        ("slug", "x" * 121),
        ("color", "red"),
        ("color", "#fff"),
        ("color", "#12345g"),
        ("color", "#1234567"),
        ("color", "#123456\n"),
        ("description", "x" * 501),
    ],
)
def test_invalid_metadata_is_rejected_on_creation_and_edit(
    field: str, value: str
) -> None:
    # Validate direct ORM writes as well as edits before any SQL is issued.
    with pytest.raises(ValueError):
        Tag(**{field: value})
    with pytest.raises(ValueError):
        setattr(Tag(name="Valid", slug="valid"), field, value)


@pytest.mark.parametrize("entity_type", SUPPORTED_ENTITY_TYPES)
def test_supported_assignment_types(entity_type: str) -> None:
    # All five target types share one registry and timestamp convention.
    assignment = TagAssignment(tag_id=1, entity_type=entity_type, entity_id=1)
    assert assignment.entity_type == entity_type
    assert assignment.created_at == assignment.updated_at


@pytest.mark.parametrize("entity_type", ["asset", "BUSINESS_TERM", "", "unknown"])
def test_invalid_assignment_type(entity_type: str) -> None:
    # Unknown types cannot silently enter the persisted catalogue vocabulary.
    with pytest.raises(ValueError):
        TagAssignment(entity_type=entity_type)


def test_registration_and_key_compatibility() -> None:
    # BIGINT identities coexist with the existing INTEGER User reference.
    assert Base.metadata.tables["tags"] is Tag.__table__
    assert Base.metadata.tables["tag_assignments"] is TagAssignment.__table__
    assert isinstance(Tag.__table__.c.id.type, BigInteger)
    for column in ("id", "tag_id", "entity_id"):
        assert isinstance(TagAssignment.__table__.c[column].type, BigInteger)
    assert type(TagAssignment.__table__.c.assigned_by.type) is Integer
    assert not TagAssignment.__table__.c.entity_id.foreign_keys


def test_tag_response_timestamps_identify_and_normalize_utc():
    # Public metadata dates must not depend on the browser or client's local timezone.
    from datetime import datetime, timedelta, timezone

    from app.tags.schemas import TagResponse

    result = TagResponse(
        id=1,
        name="Privacy",
        slug="privacy",
        created_at=datetime(2026, 10, 24, 8),
        updated_at=datetime(2026, 10, 24, 10, tzinfo=timezone(timedelta(hours=2))),
    )
    payload = result.model_dump(mode="json")
    assert payload["created_at"] == payload["updated_at"] == "2026-10-24T08:00:00Z"
