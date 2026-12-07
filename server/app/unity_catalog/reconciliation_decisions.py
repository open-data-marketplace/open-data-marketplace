"""Review and record a Unity Asset decision against its current branch and published outputs."""

import hashlib
import hmac
from collections import Counter
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, StringConstraints
from sqlalchemy import Integer, and_, any_, literal, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

from app.assets.history_service import finalize_history_unit, stage_existing_many
from app.assets.model import Asset, AssetType
from app.assets.source_sync_service import mark_assets_missing
from app.audit.service import set_audit_actor
from app.authorization.contribution_catalogue import (
    ContributionAction,
    ContributionSubject,
)
from app.authorization.contributions import ContributionScope, require_contribution
from app.authorization.policy import require_admin
from app.core.config import encryption_key
from app.data_products.compatibility_service import (
    assess_source_removal,
    released_source_outputs,
)
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.source_systems.browser_service import source_asset_containment
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.unity_catalog.reconciliation import read_reconciliation
from app.users.model import User

Decision = Literal["confirm_source_removal", "retire_from_marketplace"]
Evidence = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]


class ReconciliationProductImpact(BaseModel):
    # Current published versions identify exactly which Product release is under review.
    id: int
    name: str
    version: str
    promised_output: bool


class ReconciliationImpact(BaseModel):
    path: list[str]
    counts: dict[str, int]
    products: list[ReconciliationProductImpact]
    can_confirm_removal: bool
    token: str


class ReconciliationDecision(BaseModel):
    decision: Decision
    evidence: Evidence
    token: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


def _review(
    db: Session, actor: User, source_id: int, asset_id: int, *, lock: bool = False
) -> tuple[ReconciliationImpact, list[Asset]]:
    # Resolve a live finding by its source-local ID so retired, recovered or moved Assets cannot be confirmed.
    finding = next(
        (
            item
            for item in read_reconciliation(db, source_id, actor).findings
            if item.asset_id == asset_id
        ),
        None,
    )
    if finding is None:
        raise HTTPException(
            409, "This finding changed. Reload Reconciliation to review it again"
        )
    root = db.get_one(Asset, asset_id)
    locator = root.external_qualified_name
    assert locator is not None
    # Bind descendants to the reviewed identity, even if a replacement Schema reuses the same path.
    paths = source_asset_containment(source_id, [root.id])
    scoped = (
        select(Asset.id)
        .where(
            Asset.source_system_id == source_id,
            Asset.origin == "discovered",
            Asset.marketplace_retired_at.is_(None),
            or_(
                Asset.id == root.id,
                and_(
                    Asset.id.in_(select(paths.c.descendant_id)),
                    Asset.external_qualified_name.collate("C").startswith(
                        locator + "/", autoescape=True
                    ),
                ),
            ),
        )
        .execution_options(include_excluded_assets=True)
    )
    branch = (
        select(Asset, AssetType.code)
        .join(AssetType)
        .where(Asset.id.in_(scoped))
        .order_by(Asset.id)
        .execution_options(include_excluded_assets=True, populate_existing=True)
    )
    if lock:
        branch = branch.with_for_update(of=Asset)
    rows = db.execute(branch).all()

    # Show both promised outputs and published memberships affected by hiding this branch.
    promised = (
        released_source_outputs(source_id)
        .where(
            DataProductRelease.data_product_id == DataProduct.id,
            DataProductRelease.version == DataProduct.current_published_version,
            Asset.__table__.c.id.in_(scoped),
        )
        .correlate(DataProduct)
        .exists()
    )
    linked = (
        select(DataProductAsset.id)
        .where(
            DataProductAsset.data_product_id == DataProduct.id,
            DataProductAsset.asset_id.in_(scoped),
        )
        .exists()
    )
    products = [
        ReconciliationProductImpact(
            id=id, name=name, version=version, promised_output=output
        )
        for id, name, version, output in db.execute(
            select(
                DataProduct.id,
                DataProduct.name,
                DataProduct.current_published_version,
                promised,
            )
            .where(DataProduct.status == "published", or_(promised, linked))
            .order_by(DataProduct.id)
            .execution_options(include_excluded_assets=True)
        )
        if version is not None
    ]
    # Bind confirmation to the actor, exact branch state, finding evidence and affected release versions.
    payload = repr(
        (
            "unity-reconciliation-v1",
            actor.id,
            source_id,
            asset_id,
            finding.model_dump(mode="json"),
            [
                (
                    asset.id,
                    asset.status,
                    asset.external_qualified_name,
                    asset.updated_at,
                    asset.last_seen_at,
                )
                for asset, _ in rows
            ],
            [product.model_dump(mode="json") for product in products],
        )
    )
    token = hmac.new(
        encryption_key().get_secret_value().encode(), payload.encode(), hashlib.sha256
    ).hexdigest()
    return ReconciliationImpact(
        path=finding.path,
        counts=dict(Counter(kind for _, kind in rows)),
        products=products,
        can_confirm_removal=any(
            asset.status in {"active", "deprecated"} for asset, _ in rows
        ),
        token=token,
    ), [asset for asset, _ in rows]


def preview_reconciliation(
    db: Session, actor: User, source_id: int, asset_id: int
) -> ReconciliationImpact:
    # A preview reads impact without making any lifecycle or visibility change.
    return _review(db, actor, source_id, asset_id)[0]


def decide_reconciliation(
    db: Session,
    actor: User,
    source_id: int,
    asset_id: int,
    data: ReconciliationDecision,
) -> None:
    # Serialize confirmation with source scans, moves, deletion and configuration changes.
    require_admin(actor)
    source = db.scalar(
        select(SourceSystem)
        .where(SourceSystem.id == source_id)
        .with_for_update(of=SourceSystem)
    )
    if source is None:
        raise HTTPException(404, "Source system not found")
    if source.is_deleting or db.scalar(
        select(SourceSystemSyncRun.id)
        .where(
            SourceSystemSyncRun.source_system_id == source_id,
            SourceSystemSyncRun.status.in_(("queued", "running")),
        )
        .limit(1)
    ):
        raise HTTPException(
            409, "Wait for queued and running source scans to finish before confirming"
        )
    review, assets = _review(db, actor, source_id, asset_id, lock=True)
    if not hmac.compare_digest(review.token, data.token):
        raise HTTPException(409, "The impact changed. Review the finding again")
    removed = data.decision == "confirm_source_removal"
    if removed and not review.can_confirm_removal:
        raise HTTPException(
            409, "There are no active or deprecated Assets to mark Missing"
        )

    # Record the decision with the existing Asset history and keep all containment and Product links.
    set_audit_actor(db, actor)
    now = datetime.now(UTC).replace(tzinfo=None)
    selected = [
        asset
        for asset in assets
        if not removed or asset.status in {"active", "deprecated"}
    ]
    require_contribution(
        db,
        actor,
        authorized=True,
        action=ContributionAction.EDIT,
        scopes=list(
            {
                ContributionScope(
                    ContributionSubject.DATA_ASSET, asset.resolve_domain_id(source)
                )
                for asset in selected
            }
        ),
    )
    db.info["asset_history_provenance"] = {
        "stage": "unity_reconciliation",
        "decision": data.decision,
        "root_asset_id": asset_id,
        "evidence": data.evidence,
    }
    stage_existing_many(db, selected)
    if not removed:
        for asset in selected:
            asset.marketplace_retired_at = now
    if removed:
        mark_assets_missing(db, selected)
        # Match only affected promised outputs. Marketplace retirement leaves physical compatibility as-is.
        assess_source_removal(
            source_id,
            db,
            checked_at=now,
            confirmed_ids=select(Asset.id).where(
                Asset.id
                == any_(literal([asset.id for asset in selected], type_=ARRAY(Integer)))
            ),
        )
    db.flush()
    finalize_history_unit(db, asset_ids=[asset.id for asset in selected])
    db.commit()
