"""A published owner changes only after nomination, explicit acceptance and a new release."""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction
from app.data_products.contributions import require_product_contribution
from app.data_products.declaration_errors import declaration_error
from app.data_products.model import DataProduct, DataProductOwnershipTask
from app.users.model import User


def propose_owner(
    product: DataProduct, owner_id: int, db: Session, actor: User
) -> None:
    # Reuse existing administrator transfer authority; publication alone never grants nomination rights.
    if not policy.can_transfer_data_product_ownership(actor):
        raise HTTPException(403, "Only admins can transfer data product ownership")
    # Nomination itself creates governed work, even when it does not publish a release yet.
    require_product_contribution(
        db, actor, ContributionAction.OWNERSHIP, [product.domain_id]
    )
    owner = db.get(User, owner_id)
    if owner is None or owner.is_disabled:
        raise HTTPException(422, "Choose an enabled existing Product Owner")
    if product.status != "published":
        raise declaration_error(
            "Owner transfer requires an active published Product",
            "PRODUCT_STATUS_TRANSITION",
            "/status",
            status=409,
        )
    if product.pending_data_product_owner_id == owner_id:
        return
    # A replacement nomination supersedes earlier invitations without erasing their history.
    db.execute(
        update(DataProductOwnershipTask)
        .where(
            DataProductOwnershipTask.data_product_id == product.id,
            DataProductOwnershipTask.status == "pending",
        )
        .values(status="superseded")
    )
    product.pending_data_product_owner_id = owner_id
    product.pending_owner_acknowledged = False
    db.add(
        DataProductOwnershipTask(
            data_product_id=product.id,
            data_product_owner_id=owner_id,
            assigned_at=datetime.now(UTC).replace(tzinfo=None),
        )
    )


def accepted_owner(product: DataProduct, owner_id: int) -> bool:
    # A completed nomination is distinct from the currently published owner's acceptance.
    return (
        product.pending_data_product_owner_id == owner_id
        and product.pending_owner_acknowledged
    )


def complete_transfer(product: DataProduct, owner_id: int, db: Session) -> None:
    # Preserve the accepting person's explanation and historical tasks while applying the released owner.
    if not accepted_owner(product, owner_id):
        raise declaration_error(
            "The nominated owner must acknowledge the transfer through My tasks",
            "OWNER_ACKNOWLEDGEMENT",
            "/team/members",
            status=409,
        )
    # The completed task records the nominee’s own acceptance and explanation for the new release.
    task = db.scalar(
        select(DataProductOwnershipTask)
        .where(
            DataProductOwnershipTask.data_product_id == product.id,
            DataProductOwnershipTask.data_product_owner_id == owner_id,
            DataProductOwnershipTask.status == "completed",
        )
        .order_by(DataProductOwnershipTask.id.desc())
        .with_for_update()
    )
    if task is None:
        raise declaration_error(
            "The ownership acceptance is unavailable; request a fresh transfer",
            "OWNER_ACKNOWLEDGEMENT",
            "/team/members",
            status=409,
        )
    product.data_product_owner_id = owner_id
    product.ownership_acknowledged = True
    product.ownership_acknowledgement_motivation = task.motivation
    product.pending_data_product_owner_id = None
    product.pending_owner_acknowledged = False
