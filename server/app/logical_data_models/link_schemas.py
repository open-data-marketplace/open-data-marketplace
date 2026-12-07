"""Only the business and physical selections are writable on imported concepts."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class LogicalLinkOption(BaseModel):
    """A readable catalogue target at the same semantic level as the logical concept."""

    id: int
    name: str
    kind: Literal[
        "collection",
        "business_object",
        "business_attribute",
        "database",
        "schema",
        "table",
        "view",
        "column",
    ]
    context: str | None
    qualified_name: str | None


class LogicalLinkEditor(BaseModel):
    """Current selections and concurrency version, including explicit legacy ambiguity."""

    collection: LogicalLinkOption | None = None
    database: LogicalLinkOption | None = None
    schema_scope: LogicalLinkOption | None = None
    row_version: int
    business: LogicalLinkOption | None
    physical: LogicalLinkOption | None
    business_count: int
    physical_count: int


class LogicalLinksUpdate(BaseModel):
    """A single nullable selection per layer; imported properties are forbidden."""

    model_config = ConfigDict(extra="forbid")
    row_version: Annotated[int, Field(gt=0, strict=True)]
    business_term_id: Annotated[int, Field(gt=0, strict=True)] | None
    asset_id: Annotated[int, Field(gt=0, strict=True)] | None

    # Scope identifiers validate the selected target without changing Collections or imported Asset containers.
    collection_id: Annotated[int, Field(gt=0, strict=True)] | None = None
    database_id: Annotated[int, Field(gt=0, strict=True)] | None = None
    schema_id: Annotated[int, Field(gt=0, strict=True)] | None = None
