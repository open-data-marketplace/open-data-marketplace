"""Queue and retry the deployment of approved Data Use Contract revisions."""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.authorization.policy import can_retry_data_use_contract_deployment
from app.core.database.locks import advisory_key
from app.data_use_contracts.models import DataUseContract
from app.tags.authorization import require_enabled_user
from app.users.model import User


def deployment_lock_name(contract_id: int) -> str:
    # Workers and deletion share the same fence around physical view changes.
    return f"duc-deployment:{contract_id}"


def prevent_deletion_during_deployment(db: Session, contract_id: int) -> None:
    # Reject concurrent deletion without waiting on an external provider call.
    if not db.scalar(
        text("SELECT pg_try_advisory_xact_lock(:key)"),
        {"key": advisory_key(deployment_lock_name(contract_id))},
    ):
        raise HTTPException(
            409, "Wait for the current deployment attempt before deleting"
        )


def deployment_now() -> datetime:
    # Match the UTC timestamp convention used for approvals.
    return datetime.now(UTC).replace(tzinfo=None)


def queue_deployment(contract: DataUseContract) -> None:
    # A newly approved scope starts a fresh attempt schedule in the approval transaction.
    contract.deployment_state = "queued"
    contract.deployment_attempts = 0
    contract.deployment_next_attempt_at = deployment_now()
    contract.deployment_lease_until = None
    contract.deployment_error = None


def retry_deployment(db: Session, contract_id: int, actor: User) -> None:
    # Administrators can retry an outstanding deployment after correcting its destination.
    require_enabled_user(actor)
    if not can_retry_data_use_contract_deployment(actor):
        raise HTTPException(403, "Only administrators can retry contract deployment")
    set_audit_actor(db, actor)
    contract = db.scalar(
        select(DataUseContract)
        .where(DataUseContract.id == contract_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if contract is None:
        raise HTTPException(404, "Data use contract not found")
    if (
        contract.deployment_state not in {"blocked", "retry_scheduled"}
        or contract.effective_revision_id is None
        or contract.effective_revision_id == contract.implemented_revision_id
        or contract.status not in {"approved", "implemented"}
    ):
        raise HTTPException(409, "This deployment is not available to retry")
    queue_deployment(contract)
    db.commit()
