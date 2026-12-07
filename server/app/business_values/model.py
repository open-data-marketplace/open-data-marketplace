"""Persist individual benefits belonging to a Use Case."""

from decimal import Decimal

from sqlalchemy import CheckConstraint, Enum, ForeignKey, Numeric, text
from sqlalchemy.orm import Mapped, mapped_column

from app.business_values.enums import (
    BusinessValueSource,
    Category,
    Frequency,
    Impact,
    RecurrencePeriod,
    ValueType,
)
from app.core.database.base import Base
from app.core.database.types import String, Text


class BusinessValue(Base):
    # Keep benefit details and their numeric/recurrence rules consistent for all writers.
    __tablename__ = "business_value"
    __table_args__ = (
        CheckConstraint(
            "estimated_value IS NULL OR estimated_value >= 0",
            name="ck_business_value_non_negative",
        ),
        CheckConstraint(
            "(value_type = 'QUANTITATIVE' AND estimated_value IS NOT NULL AND unit IS NOT NULL AND CHAR_LENGTH(TRIM(unit)) > 0) OR (value_type = 'QUALITATIVE' AND estimated_value IS NULL AND unit IS NULL)",
            name="ck_business_value_measurement",
        ),
        CheckConstraint(
            "(frequency = 'RECURRING' AND recurrence_period IS NOT NULL) OR (frequency = 'ONE_OFF' AND recurrence_period IS NULL)",
            name="ck_business_value_recurrence",
        ),
        CheckConstraint("CHAR_LENGTH(TRIM(name)) > 0", name="ck_business_value_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    use_case_id: Mapped[int] = mapped_column(
        ForeignKey(
            "use_case.id", name="fk_business_value_use_case", ondelete="CASCADE"
        ),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    value_type: Mapped[ValueType] = mapped_column(
        Enum(ValueType, name="business_value_type", validate_strings=True),
        nullable=False,
    )
    category: Mapped[Category] = mapped_column(
        Enum(Category, name="business_value_category", validate_strings=True),
        nullable=False,
    )
    estimated_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    unit: Mapped[str | None] = mapped_column(String(30))
    frequency: Mapped[Frequency] = mapped_column(
        Enum(Frequency, name="business_value_frequency", validate_strings=True),
        nullable=False,
    )
    recurrence_period: Mapped[RecurrencePeriod | None] = mapped_column(
        Enum(RecurrencePeriod, name="business_value_period", validate_strings=True)
    )
    impact: Mapped[Impact] = mapped_column(
        Enum(Impact, name="business_value_impact", validate_strings=True),
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(Text)
    source: Mapped[BusinessValueSource] = mapped_column(
        Enum(BusinessValueSource, name="business_value_source", validate_strings=True),
        nullable=False,
    )
    row_version: Mapped[int] = mapped_column(
        nullable=False, default=1, server_default=text("1")
    )
