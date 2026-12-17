"""Narrow integration contracts over the checked catalogue authoring API services."""

from typing import Literal

from pydantic import Field
from sqlalchemy.orm import Session

from app.authorization.principal import Principal
from app.external_applications import catalog_write_service as writes
from app.external_applications.catalog_schemas import (
    AgentDraftTermRead,
    ApplicationDraftTermCreate,
    ApplicationGlossary,
    ApplicationGlossaryCreate,
    ApplicationGlossaryEdit,
)
from app.mcp.asset_maintenance import independent_agent


class GlossaryCreateInput(ApplicationGlossaryCreate):
    """Create an ordinary public Glossary in the agent's assigned domain."""

    confirmed: Literal[True]


class GlossaryEditInput(ApplicationGlossaryEdit):
    """Replace name and description without changing owner, hierarchy or privacy."""

    glossary_id: int = Field(gt=0)
    confirmed: Literal[True]


class DraftTermCreateInput(ApplicationDraftTermCreate):
    """Create first-draft Business Term meaning, without publication or relationship proposals."""

    confirmed: Literal[True]


def create_glossary(
    db: Session, actor: Principal, data: GlossaryCreateInput
) -> ApplicationGlossary:
    # Revalidate the same narrow API input after removing transport-only confirmation.
    return writes.create_glossary(
        ApplicationGlossaryCreate.model_validate(
            data.model_dump(exclude={"confirmed"})
        ),
        db,
        independent_agent(actor),
    )


def edit_glossary(
    db: Session, actor: Principal, data: GlossaryEditInput
) -> ApplicationGlossary:
    # Full metadata replacement shares the API's lock, scope, contribution and indexing transaction.
    return writes.edit_glossary(
        data.glossary_id,
        ApplicationGlossaryEdit(name=data.name, description=data.description),
        db,
        independent_agent(actor),
    )


def create_draft_term(
    db: Session, actor: Principal, data: DraftTermCreateInput
) -> AgentDraftTermRead:
    # A stable Term and its immutable first draft commit under the agent's own author identity.
    return writes.create_draft_term(
        ApplicationDraftTermCreate.model_validate(
            data.model_dump(exclude={"confirmed"})
        ),
        db,
        independent_agent(actor),
    )
