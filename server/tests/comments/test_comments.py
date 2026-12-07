"""Comment contracts and metadata invariants without a substitute database."""

import pytest
from sqlalchemy import BigInteger, Integer
from sqlalchemy.orm import configure_mappers

from app.comments.entity_types import COMMENTABLE_ENTITY_TYPES, validate_entity_type
from app.comments.models import Comment, CommentRevision
from app.comments.validation import validate_body
from app.core.database.base import Base
from app.tags.entity_types import SUPPORTED_ENTITY_TYPES


def test_comment_target_subset_reuses_existing_vocabulary() -> None:
    # New Tag targets do not automatically enable Comments on those entities.
    assert set(COMMENTABLE_ENTITY_TYPES) == (
        set(SUPPORTED_ENTITY_TYPES)
        - {
            "glossary",
        }
    ) | {"data_issue"}
    for kind in COMMENTABLE_ENTITY_TYPES:
        assert validate_entity_type(kind) == kind
        assert Comment(entity_type=kind).entity_type == kind
    for kind in (
        "glossary",
        "unknown",
        "DATA_PRODUCT",
        " data_asset",
    ):
        with pytest.raises(ValueError):
            Comment(entity_type=kind)


@pytest.mark.parametrize(
    "body", ["", " \n\t", "\u200b", "\x00text", "bad\x1b", "x" * 10001]
)
def test_invalid_body(body: str) -> None:
    # Reject empty, invisible, control-containing and oversized content for identities and history.
    for model in (Comment, CommentRevision):
        with pytest.raises(ValueError):
            model(body=body)


def test_body_and_reason_validation() -> None:
    # Store plain Unicode text with normalized outer whitespace; no HTML rendering is implied.
    assert (
        validate_body("  Helpful 🌍\nSecond line\ttext  ")
        == "Helpful 🌍\nSecond line\ttext"
    )
    assert len(validate_body("🌍" * 10000)) == 10000
    assert Comment(deletion_reason="  resolved  ").deletion_reason == "resolved"
    assert Comment(deletion_reason=" ").deletion_reason is None
    with pytest.raises(ValueError):
        Comment(deletion_reason="x" * 256)


def test_metadata_and_relationships() -> None:
    # IDs match shared Tags while User foreign keys retain the actual INTEGER key type.
    configure_mappers()
    for model in (Comment, CommentRevision):
        table = model.__table__
        assert table.metadata is Base.metadata
        assert isinstance(table.c.id.type, BigInteger)
        assert list(table.columns.keys())[-2:] == ["created_at", "updated_at"]
        assert all(not table.c[name].nullable for name in ("created_at", "updated_at"))
    assert type(Comment.__table__.c.author_id.type) is Integer
    assert type(CommentRevision.__table__.c.edited_by.type) is Integer
    indexes = {
        str(index.name): tuple(column.name for column in index.columns)
        for index in Comment.__table__.indexes
    }
    assert indexes["ix_comments_entity_thread"] == (
        "entity_type",
        "entity_id",
        "parent_id",
        "created_at",
        "id",
    )
    assert indexes["ix_comments_parent_id"] == ("parent_id",)
    assert indexes["ix_comments_author_id"] == ("author_id",)
    keys = {fk.parent.name: fk.ondelete for fk in Comment.__table__.foreign_keys}
    assert keys == {
        "parent_id": "RESTRICT",
        "author_id": "RESTRICT",
        "author_agent_id": "RESTRICT",
        "deleted_by": "SET NULL",
    }
    assert Comment.parent.property.lazy == "raise"


def test_comment_response_timestamps_normalize_utc_without_changing_placeholders():
    # Deleted placeholders keep nullable fields while all public timestamps have an explicit timezone.
    from datetime import datetime, timedelta, timezone

    from app.comments.schemas import CommentResponse

    result = CommentResponse(
        id=1,
        entity_type="data_product",
        entity_id=1,
        parent_id=None,
        author_id=1,
        author_name="Reviewer",
        body=None,
        deleted_at=datetime(2026, 10, 24, 9),
        row_version=2,
        created_at=datetime(2026, 10, 24, 8),
        updated_at=datetime(2026, 10, 24, 11, tzinfo=timezone(timedelta(hours=2))),
        reply_count=1,
        edited=False,
        can_edit=False,
        can_reply=False,
        can_delete=False,
    )
    payload = result.model_dump(mode="json")
    assert payload["created_at"] == "2026-10-24T08:00:00Z"
    assert payload["updated_at"] == payload["deleted_at"] == "2026-10-24T09:00:00Z"
    assert payload["body"] is None
