"""Product contribution checks shared by human, engineering and agent write adapters."""

from collections.abc import Iterable
from typing import cast

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.authorization.contribution_catalogue import (
    ContributionAction,
    ContributionSubject,
)
from app.authorization.contributions import (
    ContributionDecision,
    ContributionScope,
    contribution_decision,
    require_contribution,
)
from app.authorization.principal import PublicationPrincipal


def product_contribution_decision(
    db: Session, actor: PublicationPrincipal, domain_ids: Iterable[int]
) -> ContributionDecision:
    # Publication planning has already established validation authority; this adds current group availability.
    return contribution_decision(
        db,
        actor,
        authorized=True,
        action=ContributionAction.PUBLISH,
        scopes=[
            ContributionScope(ContributionSubject.DATA_PRODUCT, identity)
            for identity in sorted(set(domain_ids))
        ],
    )


def require_product_contribution(
    db: Session,
    actor: PublicationPrincipal,
    action: ContributionAction,
    domain_ids: Iterable[int],
) -> None:
    # Call only after existing operation authorization; locks remain held until the coordinating transaction ends.
    try:
        require_contribution(
            db,
            actor,
            authorized=True,
            action=action,
            scopes=[
                ContributionScope(ContributionSubject.DATA_PRODUCT, identity)
                for identity in sorted(set(domain_ids))
            ],
        )
    except HTTPException as error:
        # Preserve the shared denial and add the existing publication diagnostic shape for API/MCP consumers.
        detail = cast(object, error.detail)
        if isinstance(detail, dict):
            raise HTTPException(
                error.status_code,
                {
                    **detail,
                    "issues": [
                        {
                            "code": detail["code"],
                            "path": "/domain",
                            "message": detail["message"],
                        }
                    ],
                },
                headers=error.headers,
            ) from error
        raise
