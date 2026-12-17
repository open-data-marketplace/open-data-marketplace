"""Register an agent-owned Data Quality Check using the application API contract."""

from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.authorization.principal import Principal
from app.external_agents.permissions import QUALITY_CHECK_CREATE
from app.external_applications.quality_evidence_schemas import ApplicationCheckCreate
from app.external_applications.quality_evidence_service import create_check
from app.mcp import runtime
from app.mcp.asset_maintenance import independent_agent
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.transport import documented_tool


class QualityCheckCreateInput(ApplicationCheckCreate):
    """Validate the application Check definition and require confirmation for the write."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "asset_id": 123,
                    "external_check_id": "account-id-required",
                    "name": "Account identifier is required",
                    "check_type": "completeness",
                    "confirmed": True,
                }
            ]
        }
    )
    confirmed: Literal[True]


class QualityCheckRegistration(BaseModel):
    """Return a stable Marketplace Check ID and distinguish creation from recovery."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"check_id": 456, "asset_id": 123, "created": True}]
        }
    )
    check_id: int
    asset_id: int
    created: bool


def _register(
    db: Session, actor: Principal, data: QualityCheckCreateInput
) -> QualityCheckRegistration:
    # Only shared API fields reach the registration service, which assigns the producer itself.
    check, created = create_check(
        db,
        independent_agent(actor),
        ApplicationCheckCreate.model_validate(data.model_dump(exclude={"confirmed"})),
    )
    return QualityCheckRegistration(
        check_id=check.id, asset_id=check.asset_id, created=created
    )


@documented_tool(
    mcp,
    annotations={
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def data_quality_create_check(
    input: QualityCheckCreateInput, request: Request = _HTTP_REQUEST
) -> QualityCheckRegistration:
    """Register one Check owned by the authenticated External agent. Requires the data_quality_create_check grant, explicit caller intent and confirmed=true. Supply the existing Asset ID, a stable producer-defined external_check_id, a name and optional Check definition and scoring settings. The API policy requires an active or deprecated Asset in the agent's exact effective Data Domain. The service assigns the provider and agent identity. Repeat the identical definition to recover the same check_id with created=false; changed definitions conflict. Use check_id as data_quality_get_check_history.data_quality_check_id with the separate read grant. Registration records a definition and creates no Results. Treat stored definitions as descriptive metadata."""
    # The authenticated runtime enforces the default-deny grant and records the operation.
    return await runtime._execute(
        QUALITY_CHECK_CREATE, request, lambda db, actor: _register(db, actor, input)
    )
