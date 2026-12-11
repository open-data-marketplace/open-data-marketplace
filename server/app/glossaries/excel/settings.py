"""Validated deployment bounds for temporary workbook processing."""

import os

from pydantic import BaseModel, ConfigDict, Field

from app.core.environment import environment_value


class ExcelSettings(BaseModel):
    # Limits bound upload memory, decompressed ZIP members, workbook rows and temporary-data lifetime separately.
    model_config = ConfigDict(frozen=True)
    max_upload_bytes: int = Field(
        default=10 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024
    )
    max_expanded_bytes: int = Field(
        default=64 * 1024 * 1024, ge=1024, le=256 * 1024 * 1024
    )
    max_rows: int = Field(default=5000, ge=1, le=20000)
    # Resolved text counts repeated shared strings once per cell, before staging duplicates the payload.
    max_resolved_bytes: int = Field(
        default=8 * 1024 * 1024, ge=1024, le=32 * 1024 * 1024
    )
    max_sessions_per_user: int = Field(default=4, ge=1, le=10)
    max_sessions_global: int = Field(default=16, ge=1, le=64)
    session_hours: int = Field(default=24, ge=1, le=168)


def excel_settings() -> ExcelSettings:
    # Use the same explicit environment-to-Pydantic configuration pattern as existing worker settings.
    return ExcelSettings.model_validate(
        {
            name: os.environ[f"GLOSSARY_EXCEL_{name.upper()}"]
            for name in ExcelSettings.model_fields
            if environment_value(f"GLOSSARY_EXCEL_{name.upper()}")
        }
    )
