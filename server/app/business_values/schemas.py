"""Validated benefit contracts; field names follow Marketplace's snake_case API."""

from datetime import datetime
from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

from app.business_values.enums import (
    BusinessValueSource,
    Category,
    Frequency,
    Impact,
    RecurrencePeriod,
    ValueType,
)


class BusinessValueCreate(BaseModel):
    # Every saved benefit must be complete even when it has no numeric estimate.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=150)
    value_type: ValueType
    category: Category
    estimated_value: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=2
    )
    unit: str | None = Field(default=None, min_length=1, max_length=30)
    frequency: Frequency
    recurrence_period: RecurrencePeriod | None = None
    impact: Impact
    description: str | None = None
    source: BusinessValueSource

    @model_validator(mode="after")
    def validate_benefit(self) -> Self:
        # Qualitative benefits cannot carry measurements; recurring benefits need a period.
        if self.value_type == ValueType.QUANTITATIVE:
            if self.estimated_value is None or self.unit is None:
                raise ValueError(
                    "Quantitative benefits require estimated_value and unit"
                )
        elif self.estimated_value is not None or self.unit is not None:
            raise ValueError(
                "Qualitative benefits require null estimated_value and unit"
            )
        if (self.frequency == Frequency.RECURRING) != (
            self.recurrence_period is not None
        ):
            raise ValueError("Only recurring benefits require recurrence_period")
        return self


class BusinessValuePatch(BaseModel):
    # Omitted fields remain unchanged; explicit null clears only optional benefit details.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=150)
    value_type: ValueType | None = None
    category: Category | None = None
    estimated_value: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=2
    )
    unit: str | None = Field(default=None, min_length=1, max_length=30)
    frequency: Frequency | None = None
    recurrence_period: RecurrencePeriod | None = None
    impact: Impact | None = None
    description: str | None = None
    source: BusinessValueSource | None = None

    @model_validator(mode="after")
    def reject_required_nulls(self) -> Self:
        # Null must never erase required metadata during a partial edit.
        for field in self.model_fields_set & {
            "name",
            "value_type",
            "category",
            "frequency",
            "impact",
            "source",
        }:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class BusinessValueResponse(BusinessValueCreate):
    # Clients receive the version needed for their next edit or deletion.
    model_config = ConfigDict(from_attributes=True, extra="forbid")
    id: int
    use_case_id: int
    row_version: int
    created_at: datetime
    updated_at: datetime


class BusinessValueSuggestionRequest(BaseModel):
    # Bound author instructions independently of the persisted benefit description.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    prompt: str = Field(min_length=1, max_length=4000)


class BusinessValueSuggestion(BusinessValueCreate):
    # A distinct output contract serializes decimal estimates as exact strings.
    @field_serializer("estimated_value", when_used="json")
    def serialize_estimate(self, value: Decimal | None) -> str | None:
        # Normalize scientific notation before the reviewed amount reaches a decimal text input.
        return format(value, ".2f") if value is not None else None


class BusinessValueSuggestions(BaseModel):
    # Proposed benefits share the exact validation rules of manually authored benefits.
    model_config = ConfigDict(extra="forbid")
    suggestions: list[BusinessValueSuggestion] = Field(max_length=5)
