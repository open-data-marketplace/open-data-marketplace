"""Client-facing contracts for reviewed, atomic Logical Data Model imports."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class LogicalImportRequest(BaseModel):
    """The selected file and metadata are resubmitted unchanged at confirmation."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=20000)
    data_domain_id: int | None = Field(default=None, gt=0)
    application_domain_id: int | None = Field(default=None, gt=0)
    model_id: int | None = Field(default=None, gt=0)
    mode: Literal["create", "merge", "synchronize", "replace"] = "create"
    filename: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1, max_length=1000000)
    preview_token: str | None = Field(default=None, max_length=200)
    confirm_removals: bool = False

    @model_validator(mode="after")
    def validate_target(self) -> "LogicalImportRequest":
        # An explicit target prevents a name collision from updating the wrong model.
        if self.data_domain_id is None and self.application_domain_id is None:
            raise ValueError("Select at least one Data Domain or Application Domain.")
        if (self.mode == "create") != (self.model_id is None):
            raise ValueError(
                "Choose an existing model for update modes, or create a new model."
            )
        if not self.filename.lower().endswith(".dbml"):
            raise ValueError("Select a .dbml file.")
        # Bound reviewed model metadata by bytes as well as characters, independently of database capacity.
        if len(self.description.encode("utf-8")) > 60000:
            raise ValueError("The model description must fit 60 KB.")
        if len(self.content.encode("utf-8")) > 1000000:
            raise ValueError("DBML files must be at most 1 MB.")
        return self


class LogicalImportDomain(BaseModel):
    id: int
    name: str


class LogicalImportModel(BaseModel):
    id: int
    name: str
    description: str | None
    data_domain_id: int | None
    application_domain_id: int | None
    data_domain_name: str | None
    application_domain_name: str | None
    can_set_data_domain: bool
    can_set_application_domain: bool
    can_delete: bool = False


class LogicalImportOptions(BaseModel):
    can_import: bool
    domains: list[LogicalImportDomain]
    application_domains: list[LogicalImportDomain]
    models: list[LogicalImportModel]


class LogicalImportChange(BaseModel):
    object_type: Literal["entity", "attribute", "relationship", "data_type"]
    name: str
    action: Literal["add", "update", "remove", "retain"]


class LogicalImportPreview(BaseModel):
    preview_token: str | None = None
    changes: list[LogicalImportChange]
    warnings: list[str]
    errors: list[str]
    added: int
    updated: int
    removed: int
    retained: int
    status: Literal["published"] = "published"


class LogicalImportResult(BaseModel):
    model_id: int
    name: str
    status: Literal["published"] = "published"
