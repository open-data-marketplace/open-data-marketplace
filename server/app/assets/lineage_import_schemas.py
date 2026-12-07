"""Versioned Marketplace lineage contracts shared by manual and JSON workflows."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictDocument(BaseModel):
    # Reject accidental properties and coercion in external lineage documents.
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=False)


class ImportMetadata(StrictDocument):
    name: str = Field(min_length=1, max_length=255, pattern=r"\S")
    description: str = Field(default="", max_length=5000)
    source: str = Field(default="manual", max_length=100)
    externalReference: str | None = Field(default=None, max_length=255)


class ImportAsset(StrictDocument):
    uri: str = Field(min_length=1, max_length=2048)
    type: str = Field(default="table", max_length=100)


class ImportTransformation(StrictDocument):
    type: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=5000)


class ImportColumnMapping(StrictDocument):
    source: str = Field(alias="from", min_length=1, max_length=255)
    to: str = Field(min_length=1, max_length=255)


class ImportRelation(StrictDocument):
    source: str = Field(alias="from", min_length=1, max_length=2048)
    to: str = Field(min_length=1, max_length=2048)
    type: Literal["data_flow"] = "data_flow"
    transformation: ImportTransformation | None = None
    columnMappings: list[ImportColumnMapping] = Field(
        default_factory=list, max_length=1000
    )


class LineageDocument(StrictDocument):
    version: Literal["1.0"]
    metadata: ImportMetadata
    assets: list[ImportAsset] = Field(max_length=500)
    relations: list[ImportRelation] = Field(max_length=1000)


class LineageImportRequest(StrictDocument):
    # JSON text permits safe syntax diagnostics without echoing untrusted input.
    content: str = Field(max_length=2_000_000)
    mappings: dict[str, int] = Field(default_factory=dict, max_length=500)
    create_assets: list[str] = Field(default_factory=list, max_length=500)
    origin: Literal["manual", "json_import"] = "json_import"
    filename: str | None = Field(default=None, max_length=255)


class LineageIssue(BaseModel):
    severity: Literal["error", "warning"]
    code: str
    path: str
    message: str


class LineageRequestIssue(BaseModel):
    # Transport errors identify the field without reflecting credential-bearing URIs.
    code: Literal["INVALID_REQUEST"]
    path: str
    message: str


class LineageRequestValidationResponse(BaseModel):
    # Custom lineage transport validation uses field paths instead of FastAPI locations.
    detail: list[LineageRequestIssue]


class LineageResolution(BaseModel):
    uri: str
    type: str
    status: Literal[
        "Matched",
        "Create on import",
        "Not found",
        "Ambiguous",
        "Invalid URI",
        "Unauthorized",
        "Duplicate reference",
    ]
    can_create: bool = False
    source_system_name: str | None = None
    asset_id: int | None = None
    name: str | None = None


class LineageImportSummary(BaseModel):
    assets: int = 0
    relations: int = 0
    matched: int = 0
    unresolved: int = 0
    assets_created: int = 0
    duplicates: int = 0
    reused: int = 0
    created: int = 0
    errors: int = 0
    warnings: int = 0


class LineageValidation(BaseModel):
    valid: bool = False
    summary: LineageImportSummary = Field(default_factory=LineageImportSummary)
    issues: list[LineageIssue] = Field(default_factory=list)
    resolutions: list[LineageResolution] = Field(default_factory=list)
    document: LineageDocument | None = None
    import_id: str | None = None


class LineageLimits(BaseModel):
    max_bytes: int
    max_assets: int
    max_relations: int
    max_column_mappings: int


class LineageScopeWrite(StrictDocument):
    application_domain_id: int | None


class ManualRelation(StrictDocument):
    source_asset_id: int
    target_asset_id: int
    transformation: ImportTransformation | None = None


class ManualLineageRequest(StrictDocument):
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=5000)
    asset_ids: list[int] = Field(max_length=500)
    relations: list[ManualRelation] = Field(max_length=1000)
