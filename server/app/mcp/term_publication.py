"""Agent Term workspaces, content revisions and exact publication over checked API policy."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.authorization.principal import Principal
from app.external_applications import catalog_write_service as writes
from app.external_applications.catalog_schemas import (
    ApplicationPublishedTermWorkspace,
    ApplicationTermEdit,
    ApplicationTermWorkspace,
)
from app.mcp.asset_maintenance import independent_agent


class TermWorkspaceInput(BaseModel):
    """Read one eligible native Term without altering existing metadata discovery."""

    model_config = ConfigDict(extra="forbid")
    business_term_id: int = Field(gt=0)


class TermUpdateInput(ApplicationTermEdit):
    """Replace draft content only against the exact workspace state reviewed by the caller."""

    business_term_id: int = Field(gt=0)
    expected_row_version: int = Field(gt=0)
    confirmed: Literal[True]


class TermPublishInput(TermWorkspaceInput):
    """Publish the explicitly selected current working revision with optimistic concurrency."""

    revision_id: int = Field(gt=0)
    expected_row_version: int = Field(gt=0)
    confirmed: Literal[True]


def read_workspace(
    db: Session, actor: Principal, data: TermWorkspaceInput
) -> ApplicationTermWorkspace:
    # Live workspace and context grants authorize only the narrow API authoring projection.
    return writes.read_term_workspace(
        data.business_term_id, db, independent_agent(actor)
    )


def update_term(
    db: Session, actor: Principal, data: TermUpdateInput
) -> ApplicationTermWorkspace:
    # Map the typed MCP version to the API's If-Match check rather than introducing a second concurrency policy.
    return writes.change_term_content(
        data.business_term_id,
        ApplicationTermEdit.model_validate(
            data.model_dump(
                exclude={"business_term_id", "expected_row_version", "confirmed"}
            )
        ),
        str(data.expected_row_version),
        db,
        independent_agent(actor),
    )


def publish_term(
    db: Session, actor: Principal, data: TermPublishInput
) -> ApplicationPublishedTermWorkspace:
    # The explicit publish grant authorizes exact content publication; relationship proposals remain human-only.
    result = writes.change_term_content(
        data.business_term_id,
        data.revision_id,
        str(data.expected_row_version),
        db,
        independent_agent(actor),
    )
    return ApplicationPublishedTermWorkspace.model_validate(result.model_dump())
