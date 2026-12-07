"""Controlled vocabulary for benefits delivered by a Use Case."""

from enum import StrEnum


class ValueType(StrEnum):
    # A benefit is either measurable or described in words.
    QUANTITATIVE = "QUANTITATIVE"
    QUALITATIVE = "QUALITATIVE"


class Category(StrEnum):
    # Categories group benefits without implying a monetary value.
    COST_REDUCTION = "COST_REDUCTION"
    REVENUE_GROWTH = "REVENUE_GROWTH"
    PRODUCTIVITY = "PRODUCTIVITY"
    CUSTOMER_EXPERIENCE = "CUSTOMER_EXPERIENCE"
    RISK_REDUCTION = "RISK_REDUCTION"
    QUALITY = "QUALITY"
    STRATEGIC_ALIGNMENT = "STRATEGIC_ALIGNMENT"
    INNOVATION = "INNOVATION"
    SUSTAINABILITY = "SUSTAINABILITY"
    OTHER = "OTHER"


class Frequency(StrEnum):
    # Recurring benefits must declare their reporting period.
    ONE_OFF = "ONE_OFF"
    RECURRING = "RECURRING"


class RecurrencePeriod(StrEnum):
    # Periods describe how often the estimated benefit occurs.
    MONTHLY = "MONTHLY"
    QUARTERLY = "QUARTERLY"
    YEARLY = "YEARLY"


class Impact(StrEnum):
    # Impact records the author's assessment independently of numeric estimates.
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class BusinessValueSource(StrEnum):
    # Provenance distinguishes authored benefits from generated suggestions.
    MANUAL = "MANUAL"
    AI_GENERATED = "AI_GENERATED"
