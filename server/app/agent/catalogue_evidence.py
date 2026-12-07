"""Resource-specific catalogue observations inside the existing investigation receipt store."""

import hashlib
import json
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.critical_data_elements import service as cdes
from app.critical_data_elements.schemas import CDEResponse
from app.investigations import service
from app.investigations.composition import Provenance
from app.mcp import service as catalogue
from app.mcp.navigation import reference
from app.users.model import User


class CatalogueSelector(BaseModel):
    """Persist only bounded resource identities/windows; never the user's search text."""

    model_config = ConfigDict(extra="forbid")
    operation: Literal["cdes", "term", "asset", "product"]
    identities: list[int] = Field(min_length=1, max_length=5)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=5, ge=1, le=10)


def observation(db: Session, actor: User, selector: CatalogueSelector) -> dict:
    # Each disclosure reuses checked resource reads; aggregate permission grants no Term access.
    if actor.is_disabled or any(i <= 0 for i in selector.identities):
        raise HTTPException(404, "Evidence not found")
    if selector.operation == "cdes":
        return {
            "items": [
                CDEResponse.model_validate(cdes.read(db, actor, i)).model_dump(
                    mode="json"
                )
                for i in selector.identities
            ]
        }
    if len(selector.identities) != 1:
        raise HTTPException(422, "One detail identity is required")
    identity = selector.identities[0]
    if selector.operation == "product":
        return catalogue.get_data_product(
            identity, selector.limit, False, True, False, True, db, actor
        ).model_dump(mode="json")
    if selector.operation == "term":
        return catalogue.get_business_term(
            identity,
            db,
            actor,
            include_mapped_assets=True,
            mapped_assets_offset=selector.offset,
            mapped_assets_limit=selector.limit,
        ).model_dump(mode="json")
    return catalogue.get_asset(identity, db).model_dump(mode="json")


def digest(value) -> str:
    # Detect changed observations without retaining descriptions, names or connector payloads.
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def capture(conversation: str, owner: int, selector: CatalogueSelector):
    # Return exactly the checked observation whose fingerprint will be independently replayed.
    with service.SessionLocal() as db:
        actor = db.get(User, owner)
        if actor is None:
            raise HTTPException(404, "Evidence not found")
        value = observation(db, actor, selector)
    kind = {
        "cdes": "critical_data_element",
        "term": "business_term",
        "asset": "data_asset",
        "product": "data_product",
    }[selector.operation]
    refs = [reference(kind, i) for i in selector.identities]
    if selector.operation == "term":
        refs.extend(
            reference("data_asset", item["asset_id"]) for item in value["mapped_assets"]
        )
    if selector.operation == "product":
        refs.extend(
            reference("data_asset", item["id"]) for item in value["linked_data_assets"]
        )
    metadata = Provenance(
        source_tool={
            "cdes": "cde_search",
            "term": "business_term_get",
            "asset": "data_asset_get",
            "product": "data_product_get",
        }[selector.operation],
        classification="retrieved_fact",
        produced_entities=refs,
        observed_at=service.now(),
        # A search's observed identities never prove absence or completeness of a later query.
        completeness="unknown"
        if selector.operation == "cdes"
        else "complete"
        if selector.operation == "asset"
        or selector.operation == "term"
        and value["mapped_assets_meta"]["complete"]
        or selector.operation == "product"
        and value["linked_data_assets_meta"]["complete"]
        else "partial",
    )
    identity, _ = service._save_evidence(
        "general",
        conversation,
        owner,
        "catalogue_observation",
        {
            "kind": "catalogue_observation",
            "selector": selector.model_dump(),
            "snapshot_hash": digest(value),
            "provenance": metadata.model_dump(mode="json"),
        },
    )
    return value, identity


def reauthorize(db: Session, actor: User, payload: dict) -> str:
    # Expiry/ownership are enforced by the existing store before resource-specific replay.
    selector = CatalogueSelector.model_validate(payload["selector"])
    if digest(observation(db, actor, selector)) != payload["snapshot_hash"]:
        raise HTTPException(409, "Evidence changed; refresh this investigation")
    return "Authorized catalogue observations remain current; search completeness is not inferred."
