"""Comment targets reuse the catalogue vocabulary already introduced for Tags."""

from app.tags.entity_types import TagEntityType

# Glossaries are taggable but are not commentable in the initial collaboration scope.
COMMENTABLE_ENTITY_TYPES = tuple(
    kind.value
    for kind in (
        TagEntityType.DATA_PRODUCT,
        TagEntityType.BUSINESS_TERM,
        TagEntityType.DATA_ASSET,
        TagEntityType.USE_CASE,
        TagEntityType.CRITICAL_DATA_ELEMENT,
    )
) + ("data_issue",)


def validate_entity_type(value: str) -> str:
    # Keep comment targets an explicit subset rather than enabling new Tag targets automatically.
    if value not in COMMENTABLE_ENTITY_TYPES:
        raise ValueError("Unsupported comment entity type")
    return value
