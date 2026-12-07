"""Application-owned checks are executable evidence, not governed Business Rules."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from app.data_quality.model import DataQualityCheckSeverity, DataQualityResultOutcome
from app.data_quality.schemas import CheckFields


class ApplicationCheckCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    asset_id: int = Field(gt=0)
    external_check_id: str = Field(min_length=1, max_length=255)
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    check_type: str | None = Field(default=None, max_length=100)
    definition: str | None = Field(default=None, max_length=20000)
    severity: DataQualityCheckSeverity = "medium"
    weight: Decimal = Field(
        default=Decimal("1.00"), gt=0, max_digits=6, decimal_places=2
    )
    freshness_interval_hours: int | None = Field(default=None, gt=0, le=87600)


class ApplicationCheckRead(CheckFields):
    model_config = ConfigDict(from_attributes=True, str_strip_whitespace=False)

    id: int
    asset_id: int
    created_at: datetime
    updated_at: datetime
    can_publish_results: bool = False


class ApplicationCheckPage(BaseModel):
    items: list[ApplicationCheckRead]
    total: int
    offset: int
    limit: int


class ApplicationResultPublish(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    external_result_id: str = Field(min_length=1, max_length=255)
    outcome: DataQualityResultOutcome
    executed_at: datetime
    measured_value: Decimal | None = Field(
        default=None, max_digits=20, decimal_places=6
    )
    measured_value_json: JsonValue | None = None
    threshold_json: JsonValue | None = None
    message: str | None = Field(default=None, max_length=4000)
    data_timestamp: datetime | None = None
    measured_unit: str | None = Field(default=None, max_length=100)

    @field_validator("executed_at", "data_timestamp")
    @classmethod
    def aware_timestamp(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() is None:
            raise ValueError("Quality timestamps must include a timezone")
        return value
