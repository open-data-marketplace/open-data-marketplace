"""Save a review, then create exactly one governed contract when it is confirmed."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import ColumnElement, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.principal import AgentPrincipal, Principal
from app.data_products.model import DataProduct
from app.data_use_contracts import service as contracts
from app.data_use_contracts.access_request_model import AccessRequestReview
from app.data_use_contracts.access_request_schemas import (
    AccessRequestProduct,
    AccessRequestResult,
    AccessRequestSummary,
)
from app.data_use_contracts.bundle_scope import product_formats
from app.data_use_contracts.models import DataUseContract
from app.data_use_contracts.schemas import (
    DataUseContractCreate,
    DataUseContractRequest,
    RequestScopePreview,
    ReviewedRequestScope,
)
from app.external_agents.permissions import require_tool
from app.users.model import User


def summary(
    data: DataUseContractCreate,
    db: Session,
    *,
    lock: bool = False,
    actor: Principal | None = None,
) -> AccessRequestSummary:
    # Capture the named scope and responsible owners so a later confirmation is meaningful.
    activity = contracts.request_activity(data.use_case_activity_id, db, lock=lock)
    case = activity.use_case
    query = (
        select(DataProduct)
        .where(DataProduct.id.in_(data.data_product_ids))
        .order_by(DataProduct.id)
    )
    if lock:
        query = query.with_for_update(read=True).execution_options(
            populate_existing=True
        )
    products = list(db.scalars(query))
    if {product.id for product in products} != set(data.data_product_ids):
        raise HTTPException(422, "Data products must be existing data products")
    # Agent requests stay inside the assigned domain even through direct service entry points.
    if isinstance(actor, AgentPrincipal) and (
        case.domain_id != actor.domain_id
        or any(p.domain_id != actor.domain_id for p in products)
    ):
        raise HTTPException(403, "Request scope is outside the agent domain")
    owners = {
        owner.id: owner
        for owner in db.scalars(
            select(User).where(User.id.in_({p.data_product_owner_id for p in products}))
        )
    }
    return AccessRequestSummary(
        use_case_id=case.id,
        use_case_name=case.name,
        use_case_activity_id=activity.id,
        use_case_activity_name=activity.name,
        products=[
            AccessRequestProduct(
                id=p.id,
                name=p.name,
                owner_id=p.data_product_owner_id,
                owner_name=" ".join(
                    filter(
                        None,
                        (
                            owners[p.data_product_owner_id].firstname,
                            owners[p.data_product_owner_id].lastname,
                        ),
                    )
                )
                or owners[p.data_product_owner_id].username,
            )
            for p in products
        ],
    )


def _requester(actor: Principal) -> ColumnElement[bool]:
    # Separate identity columns prevent equal numeric user and agent IDs from sharing reviews.
    return (
        AccessRequestReview.requester_agent_id == actor.agent_id
        if isinstance(actor, AgentPrincipal)
        else AccessRequestReview.requester_id == actor.id
    )


def read_review(identifier: int, db: Session, actor: Principal) -> AccessRequestReview:
    # Even administrators cannot confirm a request on behalf of its requester.
    review = db.scalar(
        select(AccessRequestReview).where(
            AccessRequestReview.id == identifier,
            _requester(actor),
        )
    )
    if review is None:
        raise HTTPException(404, "Access request not found")
    return review


def result(
    review: AccessRequestReview, db: Session, actor: Principal
) -> AccessRequestResult:
    # Replay reports the saved contract's current status without creating another contract.
    contract: DataUseContract | None = None
    if review.submitted_at is not None:
        if review.contract_id is None:
            raise HTTPException(409, "The submitted contract is no longer available")
        contract = db.get(DataUseContract, review.contract_id)
        if contract is None:
            raise HTTPException(409, "The submitted contract is no longer available")
    if "use_case_activity_id" not in review.information:
        raise HTTPException(
            409, "Prepare a new request and select a Use Case Activity."
        )
    return AccessRequestResult(
        id=review.id,
        request_key=UUID(review.request_key),
        state="submitted" if review.submitted_at is not None else "review_required",
        information=DataUseContractRequest.model_validate(review.information),
        scope_preview=RequestScopePreview.model_validate(
            review.summary["scope_preview"]
        )
        if review.summary.get("scope_preview") is not None
        else None,
        summary=AccessRequestSummary.model_validate(review.summary),
        contract_id=contract.id if contract else None,
        reference=f"DUC-{contract.id:04d}" if contract else None,
        status=contract.status if contract else None,
        review_url=f"#access-requests/{review.id}",
        contract_url=f"#data-use-contracts/{contract.id}" if contract else None,
    )


def draft_content(
    data: DataUseContractCreate,
    db: Session,
    actor: Principal,
) -> tuple[dict[str, object], dict[str, object]]:
    # Bind default Includes to the exact reviewed release before saving any unstructured intent.
    review_summary = summary(data, db, actor=actor).model_dump(mode="json")
    reviewed = data.reviewed_scope if isinstance(data, DataUseContractRequest) else None
    if reviewed is not None or product_formats(db, set(data.data_product_ids)):
        preview = contracts.preview_request_scope(data, db, actor)
        review_summary["scope_preview"] = preview.model_dump(mode="json")
        if reviewed is None:
            data = DataUseContractRequest(
                **data.model_dump(exclude={"reviewed_scope"}),
                reviewed_scope=ReviewedRequestScope(
                    fingerprint=preview.fingerprint, policies=preview.policies
                ),
            )
    info = data.model_copy(
        update={"data_product_ids": sorted(data.data_product_ids)}
    ).model_dump(mode="json")
    return info, review_summary


def update_draft(
    identifier: int,
    data: DataUseContractRequest,
    key: UUID,
    db: Session,
    actor: User,
) -> AccessRequestResult:
    # Confirmation keys rotate after edits so an older browser tab cannot submit a changed draft.
    set_audit_actor(db, actor)
    review = db.scalar(
        select(AccessRequestReview)
        .where(
            AccessRequestReview.id == identifier,
            _requester(actor),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if review is None:
        raise HTTPException(404, "Access request not found")
    if review.submitted_at is not None or review.request_key != str(key):
        raise HTTPException(409, "This draft has changed or was already submitted")
    if (
        review.information.get("reviewed_scope") is not None
        and data.reviewed_scope is None
    ):
        raise HTTPException(
            422, "Send complete reviewed decisions when editing a saved scope"
        )
    information, review_summary = draft_content(data, db, actor)
    if review.information == information and review.summary == review_summary:
        db.commit()
        return result(review, db, actor)
    review.information = information
    review.summary = review_summary
    review.request_key = str(uuid4())
    db.commit()
    return result(review, db, actor)


def prepare(
    data: DataUseContractCreate, key: UUID, db: Session, actor: Principal
) -> AccessRequestResult:
    # A stable key belongs to one immutable intent; reusing it with changed inputs is a conflict.
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    if isinstance(actor, AgentPrincipal):
        # Preparing a request requires its own explicit action grant.
        require_tool(actor, "data_product_execute_access_request", "prepare")
    elif not policy.can_submit_data_use_contract(actor):
        raise HTTPException(403, "You cannot prepare a data use contract")
    if len(data.data_product_ids) > 50:
        raise HTTPException(422, "At most 50 data products can be requested together")
    information = data.model_copy(
        update={"data_product_ids": sorted(data.data_product_ids)}
    ).model_dump(mode="json")
    query = select(AccessRequestReview).where(
        _requester(actor),
        AccessRequestReview.request_key == str(key),
    )
    review = db.scalar(query)
    if review is None:
        try:
            information, review_summary = draft_content(data, db, actor)
            review = AccessRequestReview(
                requester_id=actor.id if isinstance(actor, User) else None,
                requester_agent_id=actor.agent_id
                if isinstance(actor, AgentPrincipal)
                else None,
                request_key=str(key),
                information=information,
                summary=review_summary,
            )
            db.add(review)
            db.commit()
        except IntegrityError:
            # A simultaneous preparation with this key may already have saved the review.
            db.rollback()
            review = db.scalar(query)
            if review is None:
                raise HTTPException(409, "Access request could not be saved") from None
        except Exception:
            db.rollback()
            raise
    saved = review.information
    if (
        not isinstance(data, DataUseContractRequest) or data.reviewed_scope is None
    ) and review.summary.get("scope_preview") is not None:
        # A retry without explicit decisions can only retrieve the original saved scope.
        saved = {k: v for k, v in saved.items() if k != "reviewed_scope"}
        information = {k: v for k, v in information.items() if k != "reviewed_scope"}
    if saved != information:
        raise HTTPException(409, "Request key belongs to different request information")
    return result(review, db, actor)


def submit(key: UUID, db: Session, actor: Principal) -> AccessRequestResult:
    # Lock the durable review so parallel confirmations converge on exactly one contract.
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    if not policy.can_submit_data_use_contract(actor):
        raise HTTPException(403, "You cannot submit a data use contract")
    try:
        review = db.scalar(
            select(AccessRequestReview)
            .where(
                _requester(actor),
                AccessRequestReview.request_key == str(key),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if review is None:
            raise HTTPException(404, "Access request not found")
        if review.submitted_at is None:
            if "use_case_activity_id" not in review.information:
                raise HTTPException(
                    409, "Prepare a new request and select a Use Case Activity."
                )
            data = DataUseContractRequest.model_validate(review.information)
            current = summary(data, db, lock=True, actor=actor)
            # Changed scope or ownership requires a new review instead of silent reassignment.
            if current.model_dump(mode="json") != {
                k: v for k, v in review.summary.items() if k != "scope_preview"
            }:
                raise HTTPException(
                    409, "Request details changed; prepare and review a new request"
                )
            contract = contracts.add_data_use_contract(data, db, actor)
            review.contract_id = contract.id
            review.submitted_at = datetime.now(UTC).replace(tzinfo=None)
        db.commit()
        return result(review, db, actor)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Access request could not be submitted") from None
    except Exception:
        db.rollback()
        raise
