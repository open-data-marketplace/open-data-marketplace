"""The catalogue identities that can receive shared Tags."""

from enum import StrEnum


class TagEntityType(StrEnum):
    # This vocabulary identifies targets without coupling Tags to their ORM models.
    BUSINESS_TERM = "business_term"
    GLOSSARY = "glossary"
    USE_CASE = "use_case"
    DATA_PRODUCT = "data_product"
    DATA_ASSET = "data_asset"
    CRITICAL_DATA_ELEMENT = "critical_data_element"


SUPPORTED_ENTITY_TYPES = tuple(item.value for item in TagEntityType)


def validate_entity_type(value: str) -> str:
    # Reject unsupported targets before persisting an assignment or querying cleanup.
    return TagEntityType(value).value
