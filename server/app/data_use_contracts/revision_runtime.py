"""Explicit validator and approved masking capabilities; no provisioning or approval workflow."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from fastapi import HTTPException
from pydantic import BaseModel

from app.data_use_contracts.masking_catalog import SUPPORTED_MASKS
from app.data_use_contracts.odcs_validation import (
    ODCSValidationService,
    get_odcs_validator,
)
from app.data_use_contracts.revisions import MaskRegistry


@dataclass(frozen=True)
class ApprovedMaskingPolicy:
    # Policy implementations and their parameter/output contracts are approved configuration, not owner input.
    parameters: type[BaseModel]
    output_type: str | None = None


@dataclass(frozen=True)
class RevisionRuntime:
    # Missing capabilities fail closed; an empty registry never approves arbitrary masking identifiers.
    validator: ODCSValidationService | None
    masks: Mapping[tuple[str, str], ApprovedMaskingPolicy] = field(default_factory=dict)

    @property
    def parameter_schemas(self) -> MaskRegistry:
        # The existing persistence helper consumes the same approved strict parameter schemas.
        return {identity: policy.parameters for identity, policy in self.masks.items()}


def get_revision_runtime() -> RevisionRuntime:
    # Only reviewed masking definitions enter the runtime; no owner-provided implementation is accepted.
    try:
        return RevisionRuntime(
            validator=get_odcs_validator(),
            masks={
                identity: ApprovedMaskingPolicy(
                    parameters=parameters, output_type=output_type
                )
                for identity, (parameters, output_type) in SUPPORTED_MASKS.items()
            },
        )
    except (RuntimeError, OSError):
        raise HTTPException(503, "Pinned ODCS validation is unavailable") from None
