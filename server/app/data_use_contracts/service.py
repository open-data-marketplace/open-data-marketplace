import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Select, case, delete, func, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, contains_eager, joinedload, lazyload, selectinload
from sqlalchemy.orm.interfaces import ORMOption

from app.assets.model import Asset, AssetType
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    contribution_decision,
    require_contribution,
    require_resource_contribution,
)
from app.authorization.principal import AgentPrincipal, Principal
from app.core.database.expressions import catalogue_text
from app.data_products.model import DataProduct, DataProductAsset
from app.data_products.schemas import DataProductResponse
from app.data_use_contracts.deployment_state import prevent_deletion_during_deployment
from app.data_use_contracts.generation import (
    persist_initial_revision,
    preview_initial_scope,
)
from app.data_use_contracts.models import (
    DataUseContract,
    DataUseContractDataProduct,
    DataUseContractRevision,
)
from app.data_use_contracts.overview import (
    actionable_review,
    enrich_page,
    last_activity,
    workflow_state,
)
from app.data_use_contracts.revision_schemas import AccessPolicyDocument
from app.data_use_contracts.revisions import canonical_hash
from app.data_use_contracts.schemas import (
    DataProductAssetOverviewItem,
    DataUseContractActivity,
    DataUseContractApprovalSummary,
    DataUseContractCompletedReviewPage,
    DataUseContractCreate,
    DataUseContractDataProductResponse,
    DataUseContractDetailDataProductResponse,
    DataUseContractDetailResponse,
    DataUseContractMyCompletedReview,
    DataUseContractMyPendingReview,
    DataUseContractOverviewApproval,
    DataUseContractOverviewDataProduct,
    DataUseContractOverviewDomain,
    DataUseContractOverviewItem,
    DataUseContractOverviewPage,
    DataUseContractOverviewQuery,
    DataUseContractOverviewUseCase,
    DataUseContractOverviewUser,
    DataUseContractPendingReview,
    DataUseContractPendingReviewPage,
    DataUseContractPendingReviewProduct,
    DataUseContractRequest,
    DataUseContractResponse,
    DataUseContractReviewSummary,
    DataUseContractSummary,
    DataUseContractUpdate,
    RequestScopePreview,
)
from app.data_use_contracts.status import (
    DataUseContractApprovalStatus,
    DataUseContractStatus,
)
from app.domains.model import Domain
from app.domains.schemas import DomainResponse
from app.tags.authorization import require_enabled_user
from app.use_cases.model import UseCase, UseCaseActivity
from app.use_cases.schemas import (
    UseCaseContractDataProduct,
    UseCaseContractDataProductPage,
)
from app.users.model import User
from app.users.schemas import UserIdentity


def _visible_contracts(current_user: User) -> Select[DataUseContract]:
    # All signed-in people may inspect contracts; requester and approval-owner checks govern mutations only.
    return select(DataUseContract)


def _contract_details() -> tuple[ORMOption, ...]:
    # Contract readers need display identities without loading account responsibilities.
    return (
        joinedload(DataUseContract.use_case_activity).joinedload(
            UseCaseActivity.use_case
        ),
        joinedload(DataUseContract.requested_by).lazyload(User.domain_responsibilities),
        selectinload(DataUseContract.data_products).joinedload(
            DataUseContractDataProduct.data_product
        ),
        selectinload(DataUseContract.data_products)
        .joinedload(DataUseContractDataProduct.data_product_owner)
        .lazyload(User.domain_responsibilities),
        selectinload(DataUseContract.data_products)
        .joinedload(DataUseContractDataProduct.decision_actor)
        .lazyload(User.domain_responsibilities),
    )


def read_data_use_contract(
    contract_id: int, db: Session, current_user: User
) -> DataUseContract:
    # Joined user responsibilities repeat contract rows, so consume the complete, deduplicated result.
    contract = (
        db.scalars(
            _visible_contracts(current_user)
            .where(DataUseContract.id == contract_id)
            .options(*_contract_details())
            .execution_options(populate_existing=True)
        )
        .unique()
        .one_or_none()
    )
    if contract is None:
        raise HTTPException(status_code=404, detail="Data use contract not found")
    return contract


def read_data_use_contract_detail(
    contract_id: int, db: Session, current_user: User
) -> DataUseContractDetailResponse:
    contract = read_data_use_contract(contract_id, db, current_user)
    domains = {
        domain.id: domain
        for domain in db.scalars(
            select(Domain).where(
                Domain.id.in_(
                    {row.data_product.domain_id for row in contract.data_products}
                )
            )
        )
    }
    # Review capability follows the same committed-snapshot rule as the personal overview queue.
    actionable = bool(
        db.scalar(
            select(actionable_review(current_user.id)).where(
                DataUseContract.id == contract.id
            )
        )
    )
    counts = DataUseContractApprovalSummary(total=len(contract.data_products))
    for approval in contract.data_products:
        if approval.approval_status == "approved":
            counts.approved += 1
        elif approval.approval_status == "rejected":
            counts.rejected += 1
        else:
            counts.pending += 1
    return DataUseContractDetailResponse(
        **DataUseContractResponse.model_validate(contract).model_dump(
            exclude={"data_products"}
        ),
        data_products=[
            DataUseContractDetailDataProductResponse(
                **DataUseContractDataProductResponse.model_validate(
                    approval
                ).model_dump(),
                # Copied owners and administrators review only the Product scope already assigned on this contract.
                can_review=(
                    actionable
                    and approval.approval_status == "pending"
                    and policy.can_decide_data_use_contract_approval(
                        approval, current_user
                    )
                ),
                can_edit_scope=(
                    contract.current_revision_id is not None
                    and contract.status == "proposed"
                    and approval.approval_status == "pending"
                    and policy.can_edit_data_use_contract_scope(approval, current_user)
                ),
                can_admin_approve=(
                    contract.status == "proposed"
                    and approval.approval_status == "pending"
                    and policy.can_override_data_use_contract_approval(current_user)
                ),
                domain=DataUseContractOverviewDomain.model_validate(
                    domains[approval.data_product.domain_id]
                ),
            )
            for approval in contract.data_products
        ],
        approval_summary=counts,
    )


def delete_data_use_contract(contract_id: int, db: Session, current_user: User) -> None:
    """Permanently remove a contract and its evidence, never its catalogue subjects."""
    require_enabled_user(current_user)
    if not policy.can_delete_data_use_contract(current_user):
        raise HTTPException(403, "Only administrators can delete data use contracts")
    set_audit_actor(db, current_user)
    try:
        prevent_deletion_during_deployment(db, contract_id)
        # Match revision writers' contract lock so deletion cannot race a new decision.
        contract = db.scalar(
            select(DataUseContract)
            .where(DataUseContract.id == contract_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if contract is None:
            raise HTTPException(404, "Data use contract not found")
        require_resource_contribution(db, current_user, contract, CA.DELETE)
        contract.deletion_pending = True
        contract.current_revision_id = None
        contract.effective_revision_id = None
        contract.implemented_revision_id = None
        db.flush()
        db.execute(
            delete(DataUseContractDataProduct).where(
                DataUseContractDataProduct.data_use_contract_id == contract_id
            )
        )
        # Newest-first removal preserves parent constraints without MySQL's cascade depth limit.
        revision_ids = list(
            db.scalars(
                select(DataUseContractRevision.id)
                .where(DataUseContractRevision.data_use_contract_id == contract_id)
                .order_by(DataUseContractRevision.revision_number.desc())
            )
        )
        for revision_id in revision_ids:
            db.execute(
                delete(DataUseContractRevision).where(
                    DataUseContractRevision.id == revision_id
                )
            )
        # Database SET NULL retains submitted review receipts; audit events remain independent.
        db.execute(delete(DataUseContract).where(DataUseContract.id == contract_id))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "This contract is referenced by other records and cannot be deleted."
        ) from None
    except (HTTPException, SQLAlchemyError):
        db.rollback()
        raise


def list_data_use_contracts(
    db: Session,
    current_user: User,
    query: DataUseContractOverviewQuery,
) -> DataUseContractOverviewPage:
    statement = _visible_contracts(current_user)
    if query.requested_by_me:
        statement = statement.where(
            DataUseContract.requested_by_user_id == current_user.id
        )
    if query.pending_my_approval:
        statement = statement.where(actionable_review(current_user.id))
    if query.odcs_state is not None:
        statement = statement.where(workflow_state() == query.odcs_state)
    if query.use_case_id is not None:
        statement = statement.where(DataUseContract.use_case_id == query.use_case_id)
    if query.data_product_id is not None:
        statement = statement.where(
            DataUseContract.data_products.any(
                DataUseContractDataProduct.data_product_id == query.data_product_id
            )
        )
    if query.status is not None:
        statement = statement.where(DataUseContract.status == query.status)
    if query.submitted_by_user_id is not None:
        statement = statement.where(
            DataUseContract.requested_by_user_id == query.submitted_by_user_id
        )
    if query.domain_id is not None:
        statement = statement.where(
            DataUseContract.data_products.any(
                DataUseContractDataProduct.data_product.has(
                    DataProduct.domain_id == query.domain_id
                )
            )
        )
    if query.domain_ids:
        # A Contract matches when one of its Products belongs to a selected exact Domain.
        statement = statement.where(
            DataUseContract.data_products.any(
                DataUseContractDataProduct.data_product.has(
                    DataProduct.domain_id.in_(query.domain_ids)
                )
            )
        )
    search = query.search.strip()
    if search:
        matches = [
            DataUseContract.use_case_activity.has(
                or_(
                    UseCaseActivity.name.contains(search, autoescape=True),
                    UseCaseActivity.use_case.has(
                        UseCase.name.contains(search, autoescape=True)
                    ),
                )
            ),
            DataUseContract.data_products.any(
                DataUseContractDataProduct.data_product.has(
                    DataProduct.name.contains(search, autoescape=True)
                )
            ),
        ]
        reference = re.fullmatch(r"(?:DUC-)?([0-9]+)", search, re.IGNORECASE)
        if reference:
            # IDs are MySQL signed INTs; never bind an arbitrary-size integer.
            digits = reference[1].lstrip("0") or "0"
            if len(digits) <= 10 and int(digits) <= 2147483647:
                matches.append(DataUseContract.id == int(digits))
        statement = statement.where(or_(*matches))
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    sort_fields = {
        "last_activity_at": last_activity(),
        "created_at": DataUseContract.created_at,
        "submitted_at": DataUseContract.created_at,
        "start_date": DataUseContract.start_date,
        "end_date": DataUseContract.end_date,
        "status": DataUseContract.status,
    }
    column = sort_fields[query.sort_by]
    # Open-ended contracts retain their established position before dated contracts in ascending order.
    ordering = (
        column.asc().nulls_first()
        if query.sort_direction == "asc"
        else column.desc().nulls_last()
    )
    offset, limit, page = query.pagination()
    contracts = list(
        db.scalars(
            statement.options(
                joinedload(DataUseContract.use_case_activity)
                .joinedload(UseCaseActivity.use_case)
                .lazyload("*"),
                # Overview rows show requester identity without a domain responsibility roster.
                joinedload(DataUseContract.requested_by).lazyload(
                    User.domain_responsibilities
                ),
            )
            .order_by(ordering, DataUseContract.id.desc())
            .offset(offset)
            .limit(limit)
            .execution_options(populate_existing=True)
        )
    )
    items = {
        contract.id: DataUseContractOverviewItem(
            id=contract.id,
            reference=_contract_reference(contract.id),
            purpose=contract.purpose,
            status=contract.status,
            use_case=DataUseContractOverviewUseCase.model_validate(contract.use_case),
            use_case_activity=DataUseContractActivity.model_validate(
                contract.use_case_activity
            ),
            data_products=[],
            submitted_by=_requester_summary(contract),
            submitted_at=_submitted_at(contract),
            start_date=contract.start_date,
            end_date=contract.end_date,
            approval_summary=DataUseContractApprovalSummary(),
            pending_reviews=[],
        )
        for contract in contracts
    }
    if items:
        rows = list(
            db.execute(
                select(DataUseContractDataProduct, DataProduct, Domain, User)
                .join(
                    DataProduct,
                    DataUseContractDataProduct.data_product_id == DataProduct.id,
                )
                .join(Domain, DataProduct.domain_id == Domain.id)
                .join(User, DataUseContractDataProduct.data_product_owner_id == User.id)
                # Pending-review owner labels need identity fields only.
                .options(lazyload(User.domain_responsibilities))
                .where(DataUseContractDataProduct.data_use_contract_id.in_(items))
                .order_by(DataUseContractDataProduct.id)
                .execution_options(populate_existing=True)
            )
        )
        product_ids = {product.id for _, product, _, _ in rows}
        asset_overviews: dict[int, list[DataProductAssetOverviewItem]] = {
            product_id: [] for product_id in product_ids
        }
        # One grouped read keeps asset summaries bounded by the current contract page.
        asset_counts = db.execute(
            select(
                DataProductAsset.data_product_id,
                AssetType.code,
                AssetType.name,
                func.count(DataProductAsset.asset_id),
            )
            .join(Asset, Asset.id == DataProductAsset.asset_id)
            .join(AssetType, AssetType.id == Asset.asset_type_id)
            .where(DataProductAsset.data_product_id.in_(product_ids))
            .group_by(
                DataProductAsset.data_product_id,
                AssetType.id,
                AssetType.code,
                AssetType.name,
                AssetType.sort_order,
            )
            .order_by(
                DataProductAsset.data_product_id,
                AssetType.sort_order,
                AssetType.name,
                AssetType.id,
            )
        )
        for product_id, asset_type, label, count in asset_counts:
            asset_overviews[product_id].append(
                DataProductAssetOverviewItem(
                    asset_type=asset_type,
                    label=label,
                    count=count,
                )
            )
        for approval, product, domain, owner in rows:
            item = items[approval.data_use_contract_id]
            item.data_products.append(
                DataUseContractOverviewDataProduct(
                    id=product.id,
                    name=product.name,
                    description=product.definition,
                    domain=DataUseContractOverviewDomain.model_validate(domain),
                    asset_overview=asset_overviews[product.id],
                )
            )
            item.approvals.append(
                DataUseContractOverviewApproval(
                    data_product_id=product.id,
                    data_product_name=product.name,
                    owner=_overview_user(owner),
                    status=approval.approval_status,
                    decided_at=approval.approved_or_rejected_at.replace(tzinfo=UTC)
                    if approval.approved_or_rejected_at
                    else None,
                    reapproval_required=approval.approval_status == "pending"
                    and approval.decision_revision_id is not None,
                )
            )
            # Only a copied owner receives the ordinary review shortcut, never an unrelated administrator.
            if (
                approval.approval_status == "pending"
                and owner.id == current_user.id
                and item.status in {"proposed", "rejected"}
            ):
                item.requires_my_review = True
                item.review_data_product_id = item.review_data_product_id or product.id
            counts = item.approval_summary
            counts.total += 1
            if approval.approval_status == "pending":
                counts.pending += 1
                item.pending_reviews.append(
                    DataUseContractPendingReview(
                        data_product_id=product.id,
                        data_product_name=product.name,
                        data_product_owner=_overview_user(owner),
                    )
                )
            elif approval.approval_status == "approved":
                counts.approved += 1
            else:
                counts.rejected += 1
    if items:
        enrich_page(db, contracts, items)
    return DataUseContractOverviewPage(
        items=list(items.values()),
        total=total,
        page=page,
        page_size=limit,
        total_pages=(total + limit - 1) // limit,
    )


def _contract_reference(contract_id: int) -> str:
    return f"DUC-{contract_id:04d}"


def _overview_user(user: User) -> DataUseContractOverviewUser:
    name = " ".join(part for part in (user.firstname, user.lastname) if part).strip()
    return DataUseContractOverviewUser(id=user.id, display_name=name or user.username)


def _requester_summary(contract: DataUseContract) -> DataUseContractOverviewUser:
    # Owners see agent attribution without a misleading link to a human profile.
    if contract.requested_by_agent_id is not None:
        return DataUseContractOverviewUser(
            id=contract.requested_by_agent_id,
            display_name=contract.requested_by_agent_name or "External agent",
            kind="agent",
        )
    assert contract.requested_by is not None
    return _overview_user(contract.requested_by)


def _submitted_at(contract: DataUseContract) -> datetime:
    return contract.created_at.replace(tzinfo=UTC)


def list_use_case_contract_data_products(
    use_case_id: int,
    db: Session,
    current_user: User,
    *,
    offset: int = 0,
    limit: int = 5,
) -> UseCaseContractDataProductPage:
    # This relationship read needs existence only, not the separate strategic assessment and driver catalogue.
    if db.scalar(select(UseCase.id).where(UseCase.id == use_case_id)) is None:
        raise HTTPException(status_code=404, detail="Use case not found")
    visible = (
        _visible_contracts(current_user)
        .where(DataUseContract.use_case_id == use_case_id)
        .with_only_columns(DataUseContract.id)
        .subquery()
    )
    usage = (
        select(
            DataUseContractDataProduct.data_product_id,
            func.count(
                func.distinct(DataUseContractDataProduct.data_use_contract_id)
            ).label("contract_count"),
        )
        .join(
            visible,
            visible.c.id == DataUseContractDataProduct.data_use_contract_id,
        )
        .group_by(DataUseContractDataProduct.data_product_id)
        .subquery()
    )
    total = db.scalar(select(func.count()).select_from(usage)) or 0
    rows = db.execute(
        select(DataProduct, Domain, User, usage.c.contract_count)
        .join(usage, usage.c.data_product_id == DataProduct.id)
        .join(Domain, DataProduct.domain_id == Domain.id)
        .join(User, DataProduct.data_product_owner_id == User.id)
        # Owner identities omit responsibilities, so shared reads need no responsibility query.
        .options(lazyload(User.domain_responsibilities))
        .order_by(DataProduct.name, DataProduct.id)
        .offset(offset)
        .limit(limit)
    ).unique()
    return UseCaseContractDataProductPage(
        items=[
            UseCaseContractDataProduct(
                **DataProductResponse.model_validate(product).model_dump(),
                domain=DomainResponse.model_validate(domain),
                owner=UserIdentity.model_validate(owner),
                contract_count=contract_count,
            )
            for product, domain, owner, contract_count in rows
        ],
        total=total,
    )


def summarize_data_use_contracts(
    db: Session, current_user: User, *, requested_by_me: bool = False
) -> DataUseContractSummary:
    statement = _visible_contracts(current_user)
    if requested_by_me:
        statement = statement.where(
            DataUseContract.requested_by_user_id == current_user.id
        )
    # Correlated EXISTS counts each contract once, including several pending products for one owner.
    row = db.execute(
        statement.with_only_columns(
            func.count().label("total"),
            *(
                func.count(case((DataUseContract.status == status, 1))).label(status)
                for status in ("proposed", "approved", "rejected", "implemented")
            ),
            func.count(case((actionable_review(current_user.id), 1))).label(
                "my_reviews"
            ),
            func.count(
                case((DataUseContract.requested_by_user_id == current_user.id, 1))
            ).label("my_requests"),
            maintain_column_froms=True,
        )
    ).one()
    return DataUseContractSummary.model_validate(dict(row._mapping))


def list_my_pending_reviews(
    db: Session,
    current_user: User,
    *,
    page: int = 1,
    page_size: int = 25,
    search: str = "",
    domain_id: int | None = None,
    domain_ids: list[int] | None = None,
    sort_by: Literal["submitted_at", "start_date"] = "submitted_at",
    sort_direction: Literal["asc", "desc"] = "asc",
) -> DataUseContractPendingReviewPage:
    statement = (
        select(
            DataUseContractDataProduct,
            DataUseContract,
            DataProduct,
            Domain,
            UseCase,
            UseCaseActivity.name,
            User,
        )
        .join(DataUseContractDataProduct.data_use_contract)
        .join(DataProduct, DataUseContractDataProduct.data_product_id == DataProduct.id)
        .join(Domain, DataProduct.domain_id == Domain.id)
        .join(DataUseContract.use_case_activity)
        .join(UseCaseActivity.use_case)
        .outerjoin(User, DataUseContract.requested_by_user_id == User.id)
        .where(
            DataUseContractDataProduct.data_product_owner_id == current_user.id,
            DataUseContractDataProduct.approval_status == "pending",
            DataUseContract.status != "implemented",
        )
    )
    if domain_id is not None:
        statement = statement.where(DataProduct.domain_id == domain_id)
    if domain_ids:
        # Review visibility remains unchanged within the selected catalogue Domains.
        statement = statement.where(DataProduct.domain_id.in_(domain_ids))
    search = search.strip()
    if search:
        matches = [
            column.contains(search, autoescape=True)
            for column in (
                UseCase.name,
                DataProduct.name,
                DataUseContract.requested_by_agent_name,
                User.username,
                User.firstname,
                User.lastname,
                # Full-name matches retain the catalogue's case/accent rules and literal wildcards.
                catalogue_text(func.concat(User.firstname, " ", User.lastname)),
            )
        ]
        reference = re.fullmatch(r"(?:DUC-)?([0-9]+)", search, re.IGNORECASE)
        if reference:
            digits = reference[1].lstrip("0") or "0"
            if len(digits) <= 10 and int(digits) <= 2147483647:
                matches.append(DataUseContract.id == int(digits))
        statement = statement.where(or_(*matches))
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    column = (
        DataUseContract.start_date
        if sort_by == "start_date"
        else DataUseContract.created_at
    )
    ordering = column.asc() if sort_direction == "asc" else column.desc()
    rows = db.execute(
        # Task rows display the requester's identity without loading their domain assignments.
        statement.options(
            lazyload(User.domain_responsibilities), lazyload(UseCase.strategy_links)
        )
        .order_by(ordering, DataUseContractDataProduct.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .execution_options(populate_existing=True)
    )
    items = []
    today = datetime.now(UTC).date()
    for (
        approval,
        contract,
        product,
        domain,
        use_case,
        activity_name,
        _requester_user,
    ) in rows:
        items.append(
            DataUseContractMyPendingReview(
                current_revision_id=contract.current_revision_id,
                approval_id=approval.id,
                contract_id=contract.id,
                reference=_contract_reference(contract.id),
                use_case=DataUseContractOverviewUseCase.model_validate(use_case),
                use_case_activity_name=activity_name,
                data_product=DataUseContractPendingReviewProduct(
                    id=product.id,
                    name=product.name,
                    icon=product.icon,
                    domain=DataUseContractOverviewDomain.model_validate(domain),
                ),
                submitted_by=_requester_summary(contract),
                submitted_at=_submitted_at(contract),
                start_date=contract.start_date,
                purpose=contract.purpose,
                justification=contract.justification,
                days_pending=max(0, (today - _submitted_at(contract).date()).days),
            )
        )
    return DataUseContractPendingReviewPage(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=(total + page_size - 1) // page_size,
    )


def list_my_completed_reviews(
    db: Session,
    current_user: User,
    *,
    page: int = 1,
    page_size: int = 25,
) -> DataUseContractCompletedReviewPage:
    # Attribute each completed row to the owner who both held and made that decision.
    statement = (
        select(
            DataUseContractDataProduct,
            DataUseContract,
            DataProduct,
            Domain,
            UseCase,
        )
        .join(DataUseContractDataProduct.data_use_contract)
        .join(DataProduct, DataUseContractDataProduct.data_product_id == DataProduct.id)
        .join(Domain, DataProduct.domain_id == Domain.id)
        .join(DataUseContract.use_case_activity)
        .join(UseCaseActivity.use_case)
        .where(
            DataUseContractDataProduct.data_product_owner_id == current_user.id,
            DataUseContractDataProduct.decision_actor_user_id == current_user.id,
            DataUseContractDataProduct.approval_status.in_(("approved", "rejected")),
        )
    )
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = db.execute(
        statement.order_by(
            DataUseContractDataProduct.approved_or_rejected_at.desc(),
            DataUseContractDataProduct.id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = []
    for approval, contract, product, domain, use_case in rows:
        if approval.approval_status not in ("approved", "rejected"):
            continue
        items.append(
            DataUseContractMyCompletedReview(
                approval_id=approval.id,
                contract_id=contract.id,
                reference=_contract_reference(contract.id),
                use_case=DataUseContractOverviewUseCase.model_validate(use_case),
                data_product=DataUseContractPendingReviewProduct(
                    id=product.id,
                    name=product.name,
                    icon=product.icon,
                    domain=DataUseContractOverviewDomain.model_validate(domain),
                ),
                approval_status=approval.approval_status,
                decision_date=approval.approved_or_rejected_at,
            )
        )
    return DataUseContractCompletedReviewPage(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=(total + page_size - 1) // page_size,
    )


def summarize_my_reviews(
    db: Session, current_user: User
) -> DataUseContractReviewSummary:
    row = db.execute(
        select(
            func.count(
                case(
                    (
                        (DataUseContractDataProduct.approval_status == "pending")
                        & (DataUseContract.status != "implemented"),
                        1,
                    )
                )
            ).label("pending"),
            *(
                func.count(
                    case((DataUseContractDataProduct.approval_status == state, 1))
                ).label(state)
                for state in ("approved", "rejected")
            ),
            func.count(
                case(
                    (
                        (
                            DataUseContractDataProduct.approval_status.in_(
                                ("approved", "rejected")
                            )
                        )
                        & (
                            DataUseContractDataProduct.decision_actor_user_id
                            == current_user.id
                        ),
                        1,
                    )
                )
            ).label("completed_by_me"),
        )
        .select_from(DataUseContractDataProduct)
        .join(
            DataUseContract,
            DataUseContractDataProduct.data_use_contract_id == DataUseContract.id,
        )
        .where(DataUseContractDataProduct.data_product_owner_id == current_user.id)
    ).one()
    return DataUseContractReviewSummary.model_validate(dict(row._mapping))


def update_data_use_contract(
    contract_id: int,
    data: DataUseContractUpdate,
    db: Session,
    current_user: User,
) -> DataUseContract:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    try:
        contract = db.scalar(
            _visible_contracts(current_user)
            .where(DataUseContract.id == contract_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if contract is None:
            raise HTTPException(status_code=404, detail="Data use contract not found")
        if not policy.can_update_data_use_contract(contract, current_user):
            raise HTTPException(
                status_code=403, detail="Only the requester or an admin can edit"
            )
        if contract.current_revision_id is not None:
            raise HTTPException(
                409, "Revisioned contract terms require an explicit consumer amendment"
            )
        approvals = list(
            db.scalars(
                select(DataUseContractDataProduct)
                .where(DataUseContractDataProduct.data_use_contract_id == contract_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        if contract.status == "implemented" or any(
            row.approval_status != "pending" for row in approvals
        ):
            raise HTTPException(
                status_code=409,
                detail="Only contracts with all approvals pending can be edited",
            )
        require_resource_contribution(db, current_user, contract)
        for field, value in data.model_dump().items():
            setattr(contract, field, value)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Data use contract could not be saved"
        ) from None
    except SQLAlchemyError:
        db.rollback()
        raise
    return contract


def calculate_contract_status(
    approval_statuses: Sequence[DataUseContractApprovalStatus],
) -> DataUseContractStatus:
    """Calculate owner-approval status, never the later implemented state."""
    if not approval_statuses:
        raise ValueError("A data use contract must include at least one data product")
    if "rejected" in approval_statuses:
        return "rejected"
    if all(status == "approved" for status in approval_statuses):
        return "approved"
    return "proposed"


def request_activity(
    activity_id: int, db: Session, *, lock: bool = False
) -> UseCaseActivity:
    # Validate the actual requested scope and hold its identity through contract creation.
    query = (
        select(UseCaseActivity)
        .join(UseCaseActivity.use_case)
        .options(contains_eager(UseCaseActivity.use_case))
        .where(UseCaseActivity.id == activity_id)
    )
    if lock:
        # Retain the selected Activity and its parent context through review or submission.
        query = query.with_for_update(
            read=True, of=(UseCaseActivity, UseCase)
        ).execution_options(populate_existing=True)
    activity = db.scalar(query)
    if activity is None:
        raise HTTPException(422, "Select an existing Use Case Activity.")
    return activity


def preview_request_scope(
    data: DataUseContractCreate, db: Session, actor: Principal
) -> RequestScopePreview:
    # Apply the same requester and governing domain boundaries before exposing scope metadata.
    if isinstance(actor, User):
        require_enabled_user(actor)
    parent = request_activity(data.use_case_activity_id, db).use_case
    decision = contribution_decision(
        db,
        actor,
        authorized=policy.can_submit_data_use_contract(actor),
        action=CA.CREATE,
        scopes=[ContributionScope(CS.DATA_USE_CONTRACT, parent.domain_id)],
    )
    if not decision.allowed:
        raise HTTPException(403, "You cannot request data for this Use Case Activity.")
    products = set(
        db.scalars(
            select(DataProduct.id).where(DataProduct.id.in_(data.data_product_ids))
        )
    )
    if products != set(data.data_product_ids):
        raise HTTPException(422, "Data products must be existing data products")
    # Reuse the projection builder with an in-memory identity; no review or contract rows are written.
    draft = DataUseContract(
        id=1,
        use_case_activity_id=data.use_case_activity_id,
        purpose=data.purpose,
        justification=data.justification,
        data_products=[
            DataUseContractDataProduct(data_product_id=product_id)
            for product_id in products
        ],
    )
    reviewed = data.reviewed_scope if isinstance(data, DataUseContractRequest) else None
    return preview_initial_scope(db, draft, reviewed)


def add_data_use_contract(
    data: DataUseContractCreate,
    db: Session,
    current_user: Principal,
    *,
    submission_key: UUID | None = None,
) -> DataUseContract:
    """Stage governed usage and owner snapshots inside the caller's transaction."""
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    if isinstance(current_user, User):
        # Direct service callers retain the same enabled-requester boundary as HTTP submissions.
        require_enabled_user(current_user)
    if not policy.can_submit_data_use_contract(current_user):
        raise HTTPException(
            status_code=403, detail="You cannot submit a data use contract"
        )
    product_ids = data.data_product_ids
    if not product_ids or len(product_ids) != len(set(product_ids)):
        raise HTTPException(
            status_code=422,
            detail="Data product IDs must be non-empty and unique",
        )
    activity = request_activity(data.use_case_activity_id, db, lock=True)
    parent = activity.use_case
    require_contribution(
        db,
        current_user,
        authorized=True,
        action=CA.CREATE,
        scopes=[ContributionScope(CS.DATA_USE_CONTRACT, parent.domain_id)],
    )
    # Lock current product ownership until the approval snapshots are saved.
    products = list(
        db.scalars(
            select(DataProduct)
            .where(DataProduct.id.in_(product_ids))
            .order_by(DataProduct.id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
    )
    if {product.id for product in products} != set(product_ids):
        raise HTTPException(
            status_code=422, detail="Data products must be existing data products"
        )
    # An agent cannot bypass its configured domain by supplying another catalogue identifier.
    if isinstance(current_user, AgentPrincipal):
        if parent.domain_id != current_user.domain_id or any(
            p.domain_id != current_user.domain_id for p in products
        ):
            raise HTTPException(403, "Request scope is outside the agent domain")
    contract = DataUseContract(
        **data.model_dump(exclude={"data_product_ids", "reviewed_scope"}),
        use_case_activity=activity,
        requested_by_user_id=current_user.id
        if isinstance(current_user, User)
        else None,
        requested_by_agent_id=current_user.agent_id
        if isinstance(current_user, AgentPrincipal)
        else None,
        requested_by_agent_name=current_user.name
        if isinstance(current_user, AgentPrincipal)
        else None,
        status="proposed",
        data_products=[
            DataUseContractDataProduct(
                data_product_id=product.id,
                data_product_owner_id=product.data_product_owner_id,
                approval_status="pending",
            )
            for product in products
        ],
    )
    db.add(contract)
    db.flush()
    # No submission commits until its complete original ODCS and owner snapshots have passed validation.
    persist_initial_revision(
        db,
        contract,
        current_user,
        submission_key=submission_key,
        submission_payload=data.model_dump(mode="json"),
        reviewed_scope=data.reviewed_scope
        if isinstance(data, DataUseContractRequest)
        else None,
    )
    return contract


def create_data_use_contract(
    data: DataUseContractCreate,
    db: Session,
    current_user: User,
    *,
    request_key: UUID | None = None,
) -> DataUseContract:
    """Save one governed request through the existing REST submission workflow."""
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    try:
        require_enabled_user(current_user)
        if request_key is not None:
            # Serialize caller-owned retry keys without imposing a business ban on intentional duplicate requests.
            caller = db.scalar(
                select(User)
                .where(User.id == current_user.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if caller is None:
                raise HTTPException(403, "Requester is unavailable")
            require_enabled_user(caller)
            receipt = db.scalar(
                select(DataUseContractRevision)
                .join(
                    DataUseContract,
                    DataUseContract.id == DataUseContractRevision.data_use_contract_id,
                )
                .where(
                    DataUseContract.requested_by_user_id == current_user.id,
                    DataUseContractRevision.revision_number == 1,
                    DataUseContractRevision.request_context["revision_request"][
                        "submission_key"
                    ].as_string()
                    == str(request_key),
                )
                .with_for_update()
            )
            if receipt is not None:
                metadata = receipt.request_context.get("revision_request")
                if not isinstance(metadata, dict) or metadata.get(
                    "submission_payload_hash"
                ) != canonical_hash(data.model_dump(mode="json")):
                    raise HTTPException(
                        409, "Submission key was already used for a different request"
                    )
                # The receipt is a current locking read; use the same visibility for a concurrent caller's new contract.
                existing = db.scalar(
                    select(DataUseContract)
                    .where(DataUseContract.id == receipt.data_use_contract_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                if existing is None:
                    raise HTTPException(409, "Submitted contract is unavailable")
                db.commit()
                return existing
        contract = add_data_use_contract(
            data, db, current_user, submission_key=request_key
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Data use contract could not be saved"
        ) from None
    except SQLAlchemyError:
        db.rollback()
        raise
    return contract


def approve_data_product(
    contract_id: int,
    data_product_id: int,
    db: Session,
    current_user: User,
    approval_comment: str | None = None,
    *,
    expected_revision_id: int | None = None,
    approved_scope_hash: str | None = None,
    idempotency_key: UUID | None = None,
    policies: AccessPolicyDocument | None = None,
    addendum_reason: str | None = None,
) -> DataUseContractDataProduct:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    return _record_decision(
        contract_id,
        data_product_id,
        db,
        current_user,
        "approved",
        approval_comment,
        expected_revision_id=expected_revision_id,
        approved_scope_hash=approved_scope_hash,
        idempotency_key=idempotency_key,
        policies=policies,
        addendum_reason=addendum_reason,
    )


def admin_approve_data_product(
    contract_id: int,
    data_product_id: int,
    db: Session,
    current_user: User,
    approval_comment: str,
    *,
    expected_revision_id: int | None = None,
    approved_scope_hash: str | None = None,
    idempotency_key: UUID | None = None,
    policies: AccessPolicyDocument | None = None,
    addendum_reason: str | None = None,
) -> DataUseContractDataProduct:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    if not policy.can_override_data_use_contract_approval(current_user):
        raise HTTPException(403, "Only an admin can override an approval")
    if not approval_comment.strip():
        raise HTTPException(
            status_code=422, detail="An administrator approval reason is required"
        )
    return _record_decision(
        contract_id,
        data_product_id,
        db,
        current_user,
        "approved",
        approval_comment.strip(),
        allow_admin_override=True,
        expected_revision_id=expected_revision_id,
        approved_scope_hash=approved_scope_hash,
        idempotency_key=idempotency_key,
        policies=policies,
        addendum_reason=addendum_reason,
    )


def reject_data_product(
    contract_id: int,
    data_product_id: int,
    db: Session,
    current_user: User,
    approval_comment: str,
    *,
    expected_revision_id: int | None = None,
    approved_scope_hash: str | None = None,
    idempotency_key: UUID | None = None,
) -> DataUseContractDataProduct:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    if not approval_comment or not approval_comment.strip():
        raise HTTPException(status_code=422, detail="A rejection comment is required")
    return _record_decision(
        contract_id,
        data_product_id,
        db,
        current_user,
        "rejected",
        approval_comment.strip(),
        expected_revision_id=expected_revision_id,
        approved_scope_hash=approved_scope_hash,
        idempotency_key=idempotency_key,
    )


def _record_decision(
    contract_id: int,
    data_product_id: int,
    db: Session,
    current_user: User,
    decision: Literal["approved", "rejected"],
    comment: str | None,
    *,
    allow_admin_override: bool = False,
    expected_revision_id: int | None = None,
    approved_scope_hash: str | None = None,
    idempotency_key: UUID | None = None,
    policies: AccessPolicyDocument | None = None,
    addendum_reason: str | None = None,
) -> DataUseContractDataProduct:
    try:
        # Serialize decisions on the contract before reading any approval states.
        contract = db.scalar(
            select(DataUseContract)
            .where(DataUseContract.id == contract_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if contract is None:
            raise HTTPException(status_code=404, detail="Data use contract not found")
        if contract.current_revision_id is not None:
            # All decision entry points use the revision workflow once immutable ODCS evidence exists.
            from app.data_use_contracts.owner_workflow import OwnerWorkflow
            from app.data_use_contracts.revision_runtime import get_revision_runtime

            return OwnerWorkflow(db, current_user, get_revision_runtime()).decision(
                contract_id,
                data_product_id,
                expected_revision_id=expected_revision_id,
                expected_scope_hash=approved_scope_hash,
                key=idempotency_key,
                decision=decision,
                reason=comment,
                override=allow_admin_override,
                policies=policies,
                addendum_reason=addendum_reason,
            )
        if policies is not None or addendum_reason is not None:
            raise HTTPException(422, "Scope changes require an ODCS revision")
        approvals = list(
            db.scalars(
                select(DataUseContractDataProduct)
                .where(DataUseContractDataProduct.data_use_contract_id == contract_id)
                .order_by(DataUseContractDataProduct.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        approval = next(
            (row for row in approvals if row.data_product_id == data_product_id), None
        )
        if approval is None:
            raise HTTPException(
                status_code=404, detail="Data product is not included in this contract"
            )
        if not policy.can_decide_data_use_contract_approval(
            approval, current_user
        ) and not (
            allow_admin_override
            and policy.can_override_data_use_contract_approval(current_user)
        ):
            raise HTTPException(
                status_code=403,
                detail="Only the responsible data product owner can decide",
            )
        if contract.status == "implemented":
            raise HTTPException(
                status_code=409,
                detail="Implemented data use contracts cannot receive approval decisions",
            )
        if approval.approval_status != "pending":
            raise HTTPException(
                status_code=409,
                detail="This approval has already been decided. Refresh your tasks.",
            )
        require_resource_contribution(
            db,
            current_user,
            approval,
            CA.APPROVE if decision == "approved" else CA.REJECT,
        )
        approval.approval_status = decision
        if comment is not None:
            approval.approval_comment = comment
        approval.approved_or_rejected_at = datetime.now(UTC).replace(tzinfo=None)
        approval.decision_actor_user_id = current_user.id
        approval.is_admin_override = allow_admin_override
        contract.status = calculate_contract_status(
            [row.approval_status for row in approvals]
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Data product approval could not be saved"
        ) from None
    except SQLAlchemyError:
        db.rollback()
        raise
    return approval
