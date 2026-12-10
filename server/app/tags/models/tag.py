"""Globally reusable metadata labels, independent of catalogue ownership."""

from sqlalchemy import BigInteger, Boolean, CheckConstraint, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.database.base import Base
from app.core.database.types import CaseInsensitiveString as String
from app.tags.validation import normalize_slug, validate_color, validate_name


class Tag(Base):
    # Explicit collation keeps uniqueness independent of deployment database defaults.
    __tablename__ = "tags"
    __table_args__ = (
        UniqueConstraint("name", name="uq_tags_name"),
        UniqueConstraint("slug", name="uq_tags_slug"),
        CheckConstraint("CHAR_LENGTH(TRIM(name)) > 0", name="ck_tags_name"),
        CheckConstraint(
            'name = (lower(btrim(name) COLLATE marketplace_as_ci) COLLATE "C")',
            name="ck_tags_canonical_name",
        ),
        CheckConstraint(
            "REGEXP_LIKE(slug COLLATE \"C\", '^[a-z0-9]+(-[a-z0-9]+)*$', 'c')",
            name="ck_tags_slug",
        ),
        CheckConstraint(
            "color IS NULL OR REGEXP_LIKE(color COLLATE \"C\", '^#[0-9a-fA-F]{6}$', 'c')",
            name="ck_tags_color",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(256, collation="C"), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    color: Mapped[str | None] = mapped_column(String(7))
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )

    @validates("name")
    def validate_name(self, key: str, value: str) -> str:
        # All ORM writers use the same canonical name rules.
        return validate_name(value)

    @validates("slug")
    def validate_slug(self, key: str, value: str) -> str:
        # Normalize on creation and edits, before the unique database check.
        return normalize_slug(value)

    @validates("color")
    def validate_color(self, key: str, value: str | None) -> str | None:
        # Optional color metadata must remain safe to render.
        return validate_color(value)

    @validates("description")
    def validate_description(self, key: str, value: str | None) -> str | None:
        # Reject oversized descriptions rather than relying on database truncation.
        if value is not None and len(value) > 500:
            raise ValueError("Tag description must contain at most 500 characters")
        return value
