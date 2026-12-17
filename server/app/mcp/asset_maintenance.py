"""Independent-agent Asset maintenance using the same domain policy and services as integration APIs."""

from typing import Literal

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy.orm import Session

from app.assets.schemas import AssetBusinessMetadataUpdate
from app.authorization.principal import AgentPrincipal, Principal
from app.external_applications.asset_schemas import (
    ApplicationAssetDescriptionUpdate,
    ApplicationAssetMetadataRead,
    ApplicationAssetOwnershipUpdate,
)
from app.external_applications.asset_service import update_business_metadata


class AssetDescriptionInput(ApplicationAssetDescriptionUpdate):
    """Set or clear an explicitly requested description; other Asset fields cannot be supplied."""

    asset_id: int = Field(gt=0)
    confirmed: Literal[True]


class AssetOwnershipInput(ApplicationAssetOwnershipUpdate):
    """Set a human User ID or clear the explicit assignment; normal inheritance remains unchanged."""

    asset_id: int = Field(gt=0)
    confirmed: Literal[True]


def independent_agent(actor: Principal) -> AgentPrincipal:
    # These integration capabilities grant no human administration or technical-role bypass.
    if not isinstance(actor, AgentPrincipal):
        raise HTTPException(
            403, "This tool requires an independently authorized External agent"
        )
    return actor


def change_description(
    db: Session, actor: Principal, data: AssetDescriptionInput
) -> ApplicationAssetMetadataRead:
    # The API service rechecks live grants, locks the integration and Asset, and commits history and attribution together.
    return update_business_metadata(
        data.asset_id,
        AssetBusinessMetadataUpdate(description=data.description),
        db,
        independent_agent(actor),
    )


def change_ownership(
    db: Session, actor: Principal, data: AssetOwnershipInput
) -> ApplicationAssetMetadataRead:
    # User IDs and owner-since dates follow the existing metadata service, without changing technical identity.
    return update_business_metadata(
        data.asset_id,
        AssetBusinessMetadataUpdate(data_owner_id=data.data_owner_id),
        db,
        independent_agent(actor),
    )
