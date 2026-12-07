"""Plain-text content limits shared by Comment and its historical snapshots."""

from unicodedata import category

MAX_BODY_LENGTH = 10_000


def validate_body(value: str) -> str:
    # Require visible discussion content and exclude control characters that cannot be displayed safely.
    if not isinstance(value, str):
        raise ValueError("Comment body must be text")
    value = value.strip()
    if not 1 <= len(value) <= MAX_BODY_LENGTH:
        raise ValueError("Comment body must contain between 1 and 10000 characters")
    if any(category(char) == "Cc" and char not in "\n\r\t" for char in value):
        raise ValueError("Comment body contains unsupported control characters")
    if not any(
        not char.isspace() and category(char) not in {"Cf", "Cc", "Mn", "Me"}
        for char in value
    ):
        raise ValueError("Comment body must contain visible content")
    return value


def validate_deletion_reason(value: str | None) -> str | None:
    # Moderation reasons remain optional and bounded independently of discussion content.
    if value is None or not value.strip():
        return None
    value = validate_body(value)
    if len(value) > 255:
        raise ValueError("Deletion reason must not exceed 255 characters")
    return value
