"""Public validation, remediation and commit contracts; stable codes accompany readable issues."""

from datetime import UTC, datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.business_terms.schemas import BusinessTermCreate, TermProperty


class ExcelImportOptions(BaseModel):
    # Upload controls display actual deployment limits rather than guessing a browser-only maximum.
    max_upload_bytes: int
    max_rows: int
    session_hours: int


class RowPatch(BaseModel):
    # Only editable workbook fields can be remediated; identities, versions and original values are immutable.
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=32767)
    definition: str | None = Field(default=None, max_length=32767)
    status: str | None = Field(default=None, max_length=40)
    owner_email: str | None = Field(default=None, max_length=255)
    properties: list[TermProperty] | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def reject_null_text(self) -> Self:
        # Reject unrepresentable staged JSON before remediation can mutate the saved workbook.
        values = [self.name, self.definition, self.status, self.owner_email]
        for prop in self.properties or ():
            values.extend((prop.name, prop.value))
        if any(value is not None and "\x00" in value for value in values):
            raise ValueError("Text cannot contain null characters")
        return self


class ImportIssue(BaseModel):
    # Errors block commit; warnings explain informational cells and lifecycle effects.
    code: str
    field: str | None = None
    message: str
    severity: Literal["error", "warning"] = "error"


class FieldChange(BaseModel):
    # Before/after values describe only the supported editable contract, never hidden unrelated attributes.
    field: str
    before: str | list[dict[str, str]] | int | None = None
    after: str | list[dict[str, str]] | int | None = None


class RowResult(BaseModel):
    id: int
    row_number: int
    outcome: Literal["new", "updated", "unchanged", "invalid", "conflict"]
    term_id: int | None = None
    owner_id: int | None = None
    original: dict[str, str | None]
    values: dict[str, str | None]
    changes: list[FieldChange] = Field(default_factory=list)
    issues: list[ImportIssue] = Field(default_factory=list)


class ImportSummary(BaseModel):
    total: int = 0
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    invalid: int = 0
    conflict: int = 0


class ImportView(BaseModel):
    # Offset/limit keep large staged workbooks reviewable without returning every cell on each correction.
    id: str
    glossary_id: int
    uploaded_by: int
    filename: str
    status: Literal["ready", "invalid", "committed"]
    uploaded_at: datetime
    expires_at: datetime
    committed_at: datetime | None
    row_version: int
    summary: ImportSummary
    rows: list[RowResult]
    offset: int
    limit: int
    commit_result: "CommitResult | None" = None

    @field_validator("uploaded_at", "expires_at", "committed_at")
    @classmethod
    def utc_times(cls, value: datetime | None) -> datetime | None:
        # Session deadlines are unambiguous across browser and server timezones.
        return (
            value.replace(tzinfo=UTC)
            if value is not None and value.tzinfo is None
            else value
        )


class CommitResult(BaseModel):
    # The session UUID is also the stable audit correlation reference for this all-or-nothing operation.
    import_id: str
    audit_reference: str
    created: int
    updated: int
    unchanged: int
    created_ids: list[int]
    updated_ids: list[int]
    unchanged_ids: list[int]


class StagedValidation(BaseModel):
    # Stored commands are validated again before use; the public preview never accepts caller-supplied commands.
    outcome: Literal["new", "updated", "unchanged", "invalid", "conflict"]
    term_id: int | None = None
    owner_id: int | None = None
    changes: list[FieldChange] = Field(default_factory=list)
    issues: list[ImportIssue] = Field(default_factory=list)
    command: "BusinessTermCreate | None" = None


class ExcelProblem(BaseModel):
    # Structural failures and commit validation failures share a documented stable-code shape.
    code: str
    message: str
    summary: ImportSummary | None = None
    row_version: int | None = None


class ExcelErrorResponse(BaseModel):
    detail: str | ExcelProblem
