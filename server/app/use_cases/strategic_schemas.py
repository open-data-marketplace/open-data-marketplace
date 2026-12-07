"""Write validation and read-only assessment identity shared by REST and MCP."""

from datetime import UTC, datetime
from typing import Self

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.use_cases.strategic_definitions import StrategicDriverCode, StrategicImportance
from app.users.model import User
from app.users.schemas import UserIdentity


class StrategicFields(BaseModel):
    # Legacy clients can omit every strategic field; NULL never means Medium or Low.
    strategic_importance: StrategicImportance | None = None
    strategic_drivers: list[StrategicDriverCode] = Field(
        default_factory=list, max_length=7
    )
    strategic_justification: str | None = None

    @field_validator("strategic_justification")
    @classmethod
    def normalized_justification(cls, value: str | None) -> str | None:
        # Whitespace-only optional text carries no business justification.
        return value.strip() or None if value is not None else None

    @field_validator("strategic_drivers")
    @classmethod
    def unique_drivers(
        cls, values: list[StrategicDriverCode]
    ) -> list[StrategicDriverCode]:
        # A motivation can be selected only once, independent of display order.
        if len(values) != len(set(values)):
            raise ValueError("Select each strategic driver only once")
        return values

    @model_validator(mode="after")
    def justification_for_important_cases(self) -> Self:
        # Financial benefit is deliberately absent from this manual governance decision.
        if (
            self.strategic_importance
            in {StrategicImportance.HIGH, StrategicImportance.CRITICAL}
            and not self.strategic_justification
        ):
            raise ValueError(
                "High and Critical strategic importance require a non-blank strategic justification"
            )
        return self


class StrategicPatch(BaseModel):
    # The service validates the merged assessment when a partial request omits its current importance.
    strategic_importance: StrategicImportance | None = None
    strategic_drivers: list[StrategicDriverCode] | None = Field(
        default=None, max_length=7
    )
    strategic_justification: str | None = None

    @model_validator(mode="after")
    def validate_supplied_strategy(self) -> Self:
        # Explicitly clearing required text or driver collections must not bypass boundary validation.
        if "strategic_drivers" in self.model_fields_set:
            if self.strategic_drivers is None:
                raise ValueError(
                    "strategic_drivers cannot be null; use [] to clear drivers"
                )
            StrategicFields.unique_drivers(self.strategic_drivers)
        if "strategic_justification" in self.model_fields_set:
            self.strategic_justification = StrategicFields.normalized_justification(
                self.strategic_justification
            )
            if (
                self.strategic_importance
                in {StrategicImportance.HIGH, StrategicImportance.CRITICAL}
                and not self.strategic_justification
            ):
                raise ValueError(
                    "High and Critical strategic importance require a non-blank strategic justification"
                )
        return self


class StrategicAssessmentResponse(BaseModel):
    # Server-owned identity and time are response-only: neither is accepted by any write schema.
    model_config = ConfigDict(from_attributes=True)
    strategic_importance: StrategicImportance | None = None
    strategic_drivers: list[StrategicDriverCode] = Field(
        default_factory=list,
        validation_alias=AliasChoices("strategic_driver_codes", "strategic_drivers"),
    )
    strategic_justification: str | None = None
    strategic_assessed_at: datetime | None = None
    strategic_assessed_by_user_id: int | None = None
    strategic_assessed_by: UserIdentity | None = None

    @field_validator("strategic_assessed_at")
    @classmethod
    def utc_assessment(cls, value: datetime | None) -> datetime | None:
        # MySQL stores UTC without an offset; transport responses make that UTC convention explicit.
        if value is None:
            return None
        return (
            value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        )

    @field_validator("strategic_assessed_by", mode="before")
    @classmethod
    def public_assessor(cls, value: object) -> object:
        # Reuse the existing safe identity contract rather than serializing account credentials or responsibilities.
        return (
            UserIdentity.model_validate(value, from_attributes=True)
            if isinstance(value, User)
            else value
        )


class StrategicDriverResponse(BaseModel):
    # Forms read the registered catalogue; standard write APIs never create new driver values.
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: StrategicDriverCode
    name: str
