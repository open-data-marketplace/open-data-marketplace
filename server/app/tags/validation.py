"""Shared normalization for persisted Tag metadata."""

import re

TAG_NAME_MAX_LENGTH = 256


def validate_name(value: str) -> str:
    # Canonical names let manual and discovered tags share the same identity.
    normalized = value.strip().lower()
    if not 1 <= len(normalized) <= TAG_NAME_MAX_LENGTH:
        raise ValueError("Tag name must contain between 1 and 256 characters")
    return normalized


def normalize_slug(value: str) -> str:
    # Stable lowercase, hyphen-separated identifiers keep equivalent Tags reusable.
    normalized = re.sub(r"[\s_-]+", "-", value.strip().lower())
    if len(normalized) > 120 or not re.fullmatch(
        r"[a-z0-9]+(?:-[a-z0-9]+)*", normalized
    ):
        raise ValueError("Tag slug must be 1–120 lowercase letters, digits or hyphens")
    return normalized


def validate_color(value: str | None) -> str | None:
    # Only full six-digit hexadecimal colors are stored for consistent rendering.
    if value is not None and not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError("Tag color must be a six-digit hexadecimal color")
    return value.lower() if value is not None else None
