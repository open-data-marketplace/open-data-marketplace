"""Review and transfer Table governance within a Data Domain branch."""

import hashlib
import hmac
import json
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.assets.history_service import finalize_history_unit, stage_existing_many
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import (
    ContributionAction,
    ContributionSubject,
)
from app.authorization.contributions import ContributionScope, require_contribution
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.models.term import BusinessTerm
from app.core.config import encryption_key
from app.core.dependencies import CurrentUser, DatabaseSession
from app.data_products.model import DataProduct, DataProductAsset
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.users.model import User

router = APIRouter(prefix="/domains/{branch_id}/data-assets/{asset_id}/domain-move")


class AssetDomainMoveSelection(BaseModel):
    destination_id: int = Field(gt=0)


class AssetDomainMoveConfirmation(AssetDomainMoveSelection):
    token: str = Field(pattern=r"^[a-f0-9]{64}$")


class AssetDomainMoveBlocker(BaseModel):
    kind: Literal["product", "term", "assignment"]
    id: int
    name: str


class AssetDomainMovePreview(BaseModel):
    current_path: str
    destination_path: str
    column_count: int
    blockers: list[AssetDomainMoveBlocker]
    token: str | None


def _path(db: Session, domain_id: int | None, branch_id: int) -> list[Domain]:
    # Only paths that reach the viewed Domain participate in this handover.
    path: list[Domain] = []
    visited: set[int] = set()
    while domain_id is not None and domain_id not in visited:
        visited.add(domain_id)
        domain = db.get(Domain, domain_id, populate_existing=True)
        if domain is None:
            break
        path.append(domain)
        if domain.id == branch_id:
            return path[::-1]
        domain_id = domain.parent_domain_id
    raise HTTPException(422, "Choose a move within the current Data Domain branch")


def _blockers(
    db: Session, assets: list[Asset], current_id: int, destination_id: int
) -> list[AssetDomainMoveBlocker]:
    # Preserve exact-domain relationships, including family claims without a current membership.
    ids = [asset.id for asset in assets]
    families = {asset.product_family_id for asset in assets if asset.product_family_id}
    products = db.execute(
        select(DataProduct.id, DataProduct.name)
        .where(
            DataProduct.domain_id != destination_id,
            (DataProduct.family_id.in_(families))
            | DataProduct.id.in_(
                select(DataProductAsset.data_product_id).where(
                    DataProductAsset.asset_id.in_(ids)
                )
            ),
        )
        .order_by(DataProduct.id)
    )
    blockers = [
        AssetDomainMoveBlocker(kind="product", id=id_, name=name)
        for id_, name in products
    ]
    terms = db.scalars(
        select(BusinessTerm)
        .join(
            BusinessTermAssetMapping,
            BusinessTermAssetMapping.business_term_id == BusinessTerm.id,
        )
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .where(
            BusinessTermAssetMapping.asset_id.in_(ids),
            Glossary.domain_id != destination_id,
        )
        .order_by(BusinessTerm.id)
    ).unique()
    blockers.extend(
        AssetDomainMoveBlocker(kind="term", id=term.id, name=term.name)
        for term in terms
    )
    # A Table move cannot overwrite a Column governed elsewhere or change another Source's inventory.
    blockers.extend(
        AssetDomainMoveBlocker(
            kind="assignment", id=column.id, name=column.display_name or column.name
        )
        for column in assets[1:]
        if column.effective_domain_id != current_id
        or column.source_system_id != assets[0].source_system_id
    )
    return blockers


def _review(
    db: Session,
    actor: User,
    branch_id: int,
    asset_id: int,
    destination_id: int,
    *,
    lock: bool,
) -> tuple[AssetDomainMovePreview, list[Asset]]:
    # Lock the Table before walking containment so relationship edits cannot change the confirmed selection.
    policy.require_admin(actor)
    table_query = (
        select(Asset)
        .join(AssetType)
        .where(Asset.id == asset_id, AssetType.code == "table")
    )
    table = db.scalar(
        (
            table_query.with_for_update(of=Asset) if lock else table_query
        ).execution_options(populate_existing=True)
    )
    if table is None:
        raise HTTPException(404, "Table not found")
    columns_query = (
        select(Asset)
        .join(AssetType)
        .where(
            AssetType.code == "column",
            Asset.id.in_(
                select(AssetRelationship.target_asset_id)
                .join(AssetRelationshipType)
                .where(
                    AssetRelationship.source_asset_id == asset_id,
                    AssetRelationshipType.code == "contains",
                    AssetRelationshipType.is_active.is_(True),
                )
            ),
        )
        .order_by(Asset.id)
    )
    columns = list(
        db.scalars(
            (
                columns_query.with_for_update(of=Asset) if lock else columns_query
            ).execution_options(populate_existing=True)
        )
    )
    assets = [table, *columns]
    if lock and table.source_system_id is not None:
        # Scan and Source management can lock in the reverse order, so retry through a fresh review if busy.
        try:
            source = db.get(
                SourceSystem,
                table.source_system_id,
                with_for_update={"of": SourceSystem, "nowait": True},
                populate_existing=True,
            )
        except OperationalError as error:
            if getattr(error.orig, "sqlstate", None) != "55P03":
                raise
            raise HTTPException(
                409, "The Source System is busy. Review the move again."
            ) from error
        if (
            db.scalar(
                select(SourceSystemSyncRun.id)
                .where(
                    SourceSystemSyncRun.source_system_id == table.source_system_id,
                    SourceSystemSyncRun.status.in_(("queued", "running")),
                )
                .limit(1)
            )
            is not None
        ):
            raise HTTPException(409, "Finish active source jobs before moving assets")
    else:
        source = table.source_system
    current_id = table.resolve_domain_id(source)
    if current_id is None or destination_id in {current_id, branch_id}:
        raise HTTPException(422, "Choose a different destination subdomain")
    current = _path(db, current_id, branch_id)
    destination = _path(db, destination_id, branch_id)
    if lock:
        # Keep the reviewed paths stable while applying the assignments and checking contribution settings.
        path_ids = {domain.id for domain in [*current, *destination]}
        try:
            db.scalars(
                select(Domain)
                .where(Domain.id.in_(path_ids))
                .order_by(Domain.id)
                .with_for_update(of=Domain, nowait=True)
                .execution_options(populate_existing=True)
            ).all()
        except OperationalError as error:
            if getattr(error.orig, "sqlstate", None) != "55P03":
                raise
            raise HTTPException(
                409, "A Data Domain is being updated. Review the move again."
            ) from error
        current = _path(db, current_id, branch_id)
        destination = _path(db, destination_id, branch_id)
        if path_ids != {domain.id for domain in [*current, *destination]}:
            raise HTTPException(
                409, "The Data Domain hierarchy has changed. Review the move again."
            )
        require_contribution(
            db,
            actor,
            authorized=True,
            action=ContributionAction.EDIT,
            scopes=[
                ContributionScope(ContributionSubject.DATA_ASSET, id_)
                for id_ in (current_id, destination_id)
            ],
        )
    blockers = _blockers(db, assets, current_id, destination_id)
    # Bind confirmation to the actor, both displayed paths and the exact population reviewed.
    payload = json.dumps(
        [
            "table-domain-move",
            actor.id,
            [
                [(domain.id, domain.name) for domain in path]
                for path in (current, destination)
            ],
            [
                (asset.id, asset.updated_at.isoformat(), asset.source_system_id)
                for asset in assets
            ],
        ]
    )
    token = (
        None
        if blockers
        else hmac.new(
            encryption_key().get_secret_value().encode(),
            payload.encode(),
            hashlib.sha256,
        ).hexdigest()
    )
    return AssetDomainMovePreview(
        current_path=" / ".join(domain.name for domain in current),
        destination_path=" / ".join(domain.name for domain in destination),
        column_count=len(columns),
        blockers=blockers,
        token=token,
    ), assets


@router.post("/preview")
def preview_asset_domain_move(
    branch_id: int,
    asset_id: int,
    data: AssetDomainMoveSelection,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> AssetDomainMovePreview:
    # Review performs no assignment or history writes.
    return _review(
        db, current_user, branch_id, asset_id, data.destination_id, lock=False
    )[0]


@router.post("/confirm", status_code=204)
def confirm_asset_domain_move(
    branch_id: int,
    asset_id: int,
    data: AssetDomainMoveConfirmation,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> Response:
    # Recheck dependencies under the Asset locks used by Product and Business Term writers.
    review, assets = _review(
        db, current_user, branch_id, asset_id, data.destination_id, lock=True
    )
    if review.token is None or not hmac.compare_digest(review.token, data.token):
        raise HTTPException(
            409, "The move has changed. Review the current handover before confirming."
        )

    # Store an explicit override so future scans retain the reviewed governance assignment.
    set_audit_actor(db, current_user)
    stage_existing_many(db, assets)
    for asset in assets:
        asset.data_domain_id = data.destination_id
        asset.effective_data_domain_id = data.destination_id
        asset.resolved_domain_kind = "domain"
        asset.assignment_mode = "explicit"
        asset.assignment_origin = "explicit"
        asset.assignment_rule_id = None
        asset.assignment_resolved_at = datetime.now(UTC).replace(tzinfo=None)
    finalize_history_unit(db)
    db.commit()
    return Response(status_code=204)
