"""Current compatibility is distinct from the checks recorded at publication."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.data_products.compatibility_model import CompatibilityStatus
from app.data_products.declaration_errors import DeclarationIssue
from app.data_products.publication_schemas import ReleaseChange


class SourceCompatibilityAssessment(BaseModel):
    """Expose the latest findings for a source without rewriting release history."""

    model_config = ConfigDict(from_attributes=True)

    source_system_id: int
    scan_run_id: int | None
    status: CompatibilityStatus
    findings: list[ReleaseChange]
    warnings: list[DeclarationIssue]
    created_at: datetime


class ProductCompatibilityResponse(BaseModel):
    """Report the exact current baseline and the evidence supporting its state."""

    data_product_id: int
    version: str | None
    status: CompatibilityStatus
    checked_at: datetime | None
    sources: list[SourceCompatibilityAssessment]
