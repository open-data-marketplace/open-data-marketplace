"""Reverse maintenance of the canonical logical representation."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class LogicalRepresentationOption(BaseModel):
    """Published logical identity with model and parent context for disambiguation."""

    id: int
    name: str
    kind: Literal["logical_data_model", "logical_entity", "logical_attribute"]
    model_id: int
    context: str | None


class LogicalRepresentationEditor(BaseModel):
    """Current representation, its model scope and a concurrency snapshot."""

    version: str
    model: LogicalRepresentationOption | None
    logical: LogicalRepresentationOption | None
    logical_count: int


class LogicalRepresentationUpdate(BaseModel):
    """One nullable representation; revision content is never writable here."""

    model_config = ConfigDict(extra="forbid")
    version: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    logical_concept_id: Annotated[int, Field(gt=0, strict=True)] | None
    logical_model_id: Annotated[int, Field(gt=0, strict=True)] | None = None
