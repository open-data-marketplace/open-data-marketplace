"""Apply one password policy when a local credential is created or replaced."""

from typing import Annotated

from pydantic import AfterValidator, Field

PASSWORD_REQUIREMENTS = (
    "Use 12 to 128 characters with at least one uppercase letter, one lowercase "
    "letter, one digit, and one symbol (spaces do not count as symbols)."
)


def validate_local_password(value: str) -> str:
    # Check new secrets only; existing hashes and sign-in credentials keep their current behavior.
    if not (
        any(character.isupper() for character in value)
        and any(character.islower() for character in value)
        and any(character.isdecimal() for character in value)
        and any(
            character.isprintable()
            and not character.isalnum()
            and not character.isspace()
            for character in value
        )
    ):
        raise ValueError(PASSWORD_REQUIREMENTS)
    return value


# OpenAPI advertises the same length bounds and requirements enforced by every local password write.
LocalPassword = Annotated[
    str,
    Field(min_length=12, max_length=128, description=PASSWORD_REQUIREMENTS),
    AfterValidator(validate_local_password),
]
