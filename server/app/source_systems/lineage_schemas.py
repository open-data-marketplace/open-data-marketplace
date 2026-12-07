"""Source-wide lineage configuration and separate collection outcomes."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.connectors.lineage import LineageCapability, LineageFile


class SourceLineageSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    import_lineage: bool = False
    provider: Literal["native", "fixture_file"] = "native"
    fixture: LineageFile | None = None

    @model_validator(mode="after")
    def provider_configuration(self):
        # A fixture provider requires an explicit validated document; native collection cannot consume it.
        if (self.provider == "fixture_file") != (self.fixture is not None):
            raise ValueError(
                "The file provider requires an explicit lineage file; native providers do not accept one"
            )
        return self


class LineageOutcome(BaseModel):
    status: Literal[
        "disabled",
        "success",
        "partial",
        "unsupported",
        "unavailable",
        "permission_denied",
        "cancelled",
        "error",
    ] = "disabled"
    provider: str = "none"
    label: str = "Lineage collection disabled"
    complete: bool = False
    observations_fetched: int = 0
    observations_deduplicated: int = 0
    relationships_created: int = 0
    relationships_refreshed: int = 0
    unresolved_endpoints: int = 0
    excluded_endpoints: int = 0
    external_endpoints: int = 0
    unsupported_capability: int = 0
    errors: int = 0
    diagnostics: list[str] = Field(default_factory=list)
    scope_limited: bool = True


class SourceLineageRead(SourceLineageSettings):
    capability: LineageCapability
    last_outcome: LineageOutcome | None = None
