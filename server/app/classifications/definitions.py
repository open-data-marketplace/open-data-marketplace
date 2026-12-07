"""The closed enterprise confidentiality vocabulary and direct-assignment targets."""

from dataclasses import dataclass
from enum import StrEnum


class ClassificationTargetType(StrEnum):
    # All technical asset levels share DATA_ASSET; no parallel hierarchy is introduced.
    DATA_ASSET = "DATA_ASSET"
    CRITICAL_DATA_ELEMENT = "CRITICAL_DATA_ELEMENT"
    DATA_PRODUCT = "DATA_PRODUCT"
    TAG = "TAG"


@dataclass(frozen=True)
class ClassificationDefinition:
    # Codes and ranks are durable reference values, never user-authored metadata.
    code: str
    name: str
    rank: int
    description: str


CLASSIFICATIONS = (
    ClassificationDefinition(
        "PUBLIC", "Public", 1, "Information suitable for public disclosure."
    ),
    ClassificationDefinition(
        "INTERNAL", "Internal", 2, "Information intended for internal use."
    ),
    ClassificationDefinition(
        "CONFIDENTIAL",
        "Confidential",
        3,
        "Information restricted to authorized recipients.",
    ),
    ClassificationDefinition(
        "HIGHLY_CONFIDENTIAL",
        "Highly Confidential",
        4,
        "Information requiring the most restrictive confidentiality handling.",
    ),
)

# Pairing all three attributes also prevents a valid code from acquiring another priority.
DEFINITION_CHECK = " OR ".join(
    f"(code = '{item.code}' AND name = '{item.name}' AND rank = {item.rank})"
    for item in CLASSIFICATIONS
)
TARGET_TYPE_CHECK = (
    "target_type IN ("
    + ", ".join(repr(item.value) for item in ClassificationTargetType)
    + ")"
)


def validate_definition(code: str, name: str, rank: int) -> None:
    # Unclassified is the absence of an assignment, never a fifth reference definition.
    if not any(
        (code, name, rank) == (item.code, item.name, item.rank)
        for item in CLASSIFICATIONS
    ):
        raise ValueError(
            "Classification must use one of the four fixed code, name and rank combinations"
        )
