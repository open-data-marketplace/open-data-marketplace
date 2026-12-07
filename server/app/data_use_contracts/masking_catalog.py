"""Small reviewed masking catalog; implementations are reserved for future provisioning."""

from pydantic import BaseModel, ConfigDict, Field


class RedactionParameters(BaseModel):
    # A replacement is data, never an expression or executable SQL supplied by an owner.
    model_config = ConfigDict(extra="forbid", strict=True)
    replacement: str = Field(default="[REDACTED]", max_length=255)


# New policies require a reviewed ID/version, parameter schema and output contract before acceptance.
SUPPORTED_MASKS: dict[tuple[str, str], tuple[type[BaseModel], str]] = {
    ("redact", "1"): (RedactionParameters, "string")
}
