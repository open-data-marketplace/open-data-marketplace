"""Credential-safe validation shared by Source system connection options."""

from typing import Self

from pydantic import (
    BaseModel,
    ConfigDict,
    ModelWrapValidatorHandler,
    ValidationError,
    model_validator,
)
from pydantic_core import InitErrorDetails


class _RedactedConnectionModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    @model_validator(mode="wrap")
    @classmethod
    def redact_validation_input(
        cls, value: object, handler: ModelWrapValidatorHandler[Self]
    ) -> Self:
        try:
            return handler(value)
        except ValidationError as error:
            # FastAPI also serializes structured errors, not just their messages.
            details = [
                InitErrorDetails(
                    type=item["type"],
                    loc=item["loc"],
                    ctx=item.get("ctx", {}),
                    input=None,
                )
                for item in error.errors(include_input=False)
            ]
            raise ValidationError.from_exception_data(
                cls.__name__, details, hide_input=True
            ) from None
