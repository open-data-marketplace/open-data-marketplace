from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import quote

from fastapi import (
    HTTPException,
)
from sqlalchemy import case, delete, false, func, literal, or_, select, update
from sqlalchemy.exc import DatabaseError, IntegrityError
from sqlalchemy.orm import Load, Session, contains_eager, joinedload

import app.business_terms.repository as business_term_repository
import app.business_terms.service as business_term_service
import app.glossaries.repository as glossary_repository
import app.glossaries.service as glossary_service
from app.activity.service import record_marketplace_view
from app.assets import service as asset_service
from app.assets.model import Asset, AssetStatus, AssetType
from app.assets.schemas import AssetRead
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction
from app.authorization.domain_scope import responsibility_in_domain
from app.authorization.principal import AgentPrincipal, Principal
from app.business_terms.models.term import BusinessTerm
from app.classifications.definitions import ClassificationTargetType
from app.classifications.repository import delete_for_targets
from app.core.database.errors import (
    INVARIANT_CONFLICT_STATES,
    RETRYABLE_TRANSACTION_STATES,
    sqlstate,
)
from app.core.database.row_version import check_row_version
from app.core.database.transactions import commit_deletion
from app.data_products import (
    application_service,
    okf_assets,
    ownership_transfer,
    publication_service,
    successor_service,
)
from app.data_products.contributions import require_product_contribution
from app.data_products.detail_schemas import ProductMajorSummary
from app.data_products.membership import (
    REMOVAL_FORBIDDEN_REASON,
    SELECTABLE_ASSET_TYPE,
    lock_membership_assets,
    require_asset_domain,
    require_asset_removal_allowed,
    require_selectable_asset,
    stage_memberships,
)
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.data_products.model import (
    DataProductOwnershipTask as DataProductOwnershipTaskRecord,
)
from app.data_products.publication_schemas import Channel
from app.data_products.review import enqueue_review
from app.data_products.schemas import (
    AvailableDataProductAssetPageResponse,
    AvailableDataProductAssetResponse,
    DataProductAssetPageResponse,
    DataProductAssetResponse,
    DataProductBusinessTermResponse,
    DataProductCreate,
    DataProductOwnershipAcknowledgement,
    DataProductOwnershipTask,
    DataProductOwnershipTaskPage,
    DataProductOwnershipTaskSummary,
    DataProductUpdate,
    DataProductWrite,
    ProductAssetSource,
)
from app.data_products.status import has_publication_history, require_status_transition
from app.data_products.term_membership import require_term_domain
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.semantic_index.indexing import catalogue
from app.semantic_index.model import SemanticEntityType as SemanticEntity
from app.source_systems.model import SourceSystem
from app.tags.assignment_repository import delete_for_entities
from app.tags.entity_types import TagEntityType
from app.tags.filtering import TagFilter, tag_predicate
from app.use_cases.model import UseCase
from app.users.model import User


def get_data_product_or_404(product_id: int, db: Session) -> DataProduct:
    product = db.get(DataProduct, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Data product not found")
    return product


def read_data_product_summaries(
    product_ids: Sequence[int], db: Session
) -> dict[int, tuple[DataProduct, User, Domain | None]]:
    # Hydrate an already-authorized bounded page without members or owner responsibilities.
    if not product_ids:
        return {}
    statement = (
        select(DataProduct, User, Domain)
        .outerjoin(User, User.id == DataProduct.data_product_owner_id)
        .outerjoin(Domain, Domain.id == DataProduct.domain_id)
        .where(DataProduct.id.in_(product_ids))
        .options(
            Load(DataProduct)
            .load_only(
                DataProduct.id,
                DataProduct.name,
                DataProduct.definition,
                DataProduct.domain_id,
                DataProduct.family_id,
                DataProduct.family_public_id,
                DataProduct.major_version,
                DataProduct.predecessor_id,
                DataProduct.publication_method,
                DataProduct.current_published_version,
                DataProduct.status,
                DataProduct.type,
                raiseload=True,
            )
            .raiseload("*"),
            Load(User)
            .load_only(
                User.id, User.username, User.firstname, User.lastname, raiseload=True
            )
            .raiseload("*"),
            Load(Domain)
            .load_only(Domain.id, Domain.name, raiseload=True)
            .raiseload("*"),
        )
    )
    summaries: dict[int, tuple[DataProduct, User, Domain | None]] = {}
    for product, owner, domain in db.execute(statement):
        if owner is None:
            raise HTTPException(status_code=404, detail="Data product not found")
        summaries[product.id] = (product, owner, domain)
    # A disappearing or newly unreadable Product must not silently shrink the selected page.
    if set(product_ids) - summaries.keys():
        raise HTTPException(status_code=404, detail="Data product not found")
    return summaries


@dataclass(frozen=True)
class AssetProductPage:
    # The first readable membership remains independent of the requested relationship page.
    first: tuple[DataProduct, User] | None
    items: list[tuple[DataProduct, User]]
    total: int | None


def read_asset_product_pages(
    asset_ids: Sequence[int],
    db: Session,
    *,
    included: bool,
    offset: int,
    limit: int,
) -> dict[int, AssetProductPage]:
    # Callers supply an already-authorized Asset page; session visibility applies before ranking/counting.
    if not asset_ids:
        return {}
    memberships = (
        select(
            DataProductAsset.asset_id,
            DataProduct.id.label("product_id"),
            func.count().over(partition_by=DataProductAsset.asset_id).label("total"),
            func.row_number()
            .over(
                partition_by=DataProductAsset.asset_id,
                order_by=DataProduct.id,
            )
            .label("position"),
        )
        .join(DataProduct, DataProduct.id == DataProductAsset.data_product_id)
        .where(DataProductAsset.asset_id.in_(asset_ids))
        .subquery()
    )
    selected = memberships.c.position == 1
    if included:
        selected = or_(
            selected, memberships.c.position.between(offset + 1, offset + limit)
        )
    # Fetch only selected memberships plus one first reference, never Product definitions or graphs.
    rows = db.execute(
        select(
            memberships.c.asset_id,
            memberships.c.position,
            memberships.c.total,
            DataProduct,
            User,
        )
        .join(DataProduct, DataProduct.id == memberships.c.product_id)
        .outerjoin(User, User.id == DataProduct.data_product_owner_id)
        .where(selected)
        .order_by(memberships.c.asset_id, memberships.c.position)
        .options(
            Load(DataProduct)
            .load_only(
                DataProduct.id,
                DataProduct.name,
                DataProduct.data_product_owner_id,
                raiseload=True,
            )
            .raiseload("*"),
            Load(User)
            .load_only(
                User.id, User.username, User.firstname, User.lastname, raiseload=True
            )
            .raiseload("*"),
        )
    )
    first: dict[int, tuple[DataProduct, User]] = {}
    totals: dict[int, int] = {}
    items: dict[int, list[tuple[DataProduct, User]]] = {
        asset_id: [] for asset_id in asset_ids
    }
    for asset_id, position, total, product, owner in rows:
        if owner is None:
            raise HTTPException(409, "Asset product ownership changed")
        if position == 1:
            first[asset_id] = (product, owner)
            totals[asset_id] = total
        if included and offset < position <= offset + limit:
            items[asset_id].append((product, owner))
    # Window totals and selected memberships share one SQL snapshot, without transferring the full population.
    return {
        asset_id: AssetProductPage(
            first=first.get(asset_id),
            items=items[asset_id],
            total=totals.get(asset_id, 0) if included else None,
        )
        for asset_id in asset_ids
    }


def require_data_product_access(
    product: DataProduct, current_user: User, db: Session
) -> None:
    if not policy.can_manage_data_product(db, product, current_user):
        raise HTTPException(
            status_code=403, detail="You cannot manage this data product"
        )


def validate_data_product_references(data: DataProductWrite, db: Session) -> None:
    if db.get(Domain, data.domain_id) is None:
        raise HTTPException(
            status_code=422, detail="Data domain must be an existing domain"
        )
    if db.get(User, data.data_product_owner_id) is None:
        raise HTTPException(
            status_code=422, detail="Data product owner must be an existing user"
        )


def commit_data_product(
    product: DataProduct, db: Session, *, commit: bool = True
) -> DataProduct:
    try:
        db.flush()
        if catalogue.worker_settings().indexing_enabled:
            catalogue.entities_changed(db, [(SemanticEntity.DATA_PRODUCT, product.id)])
        if commit:
            from app.assets.history_service import finalize_history_unit

            finalize_history_unit(db)
            db.commit()
    except DatabaseError as exc:
        db.rollback()
        if (
            not isinstance(exc, IntegrityError)
            and sqlstate(exc) not in INVARIANT_CONFLICT_STATES
        ):
            raise
        raise HTTPException(
            status_code=409, detail="Data product could not be saved"
        ) from None
    if commit:
        db.refresh(product)
    return product


def validate_publication(
    data: DataProductWrite,
    db: Session,
    current_user: User,
    product: DataProduct | None = None,
) -> None:
    """Only publish products with linked data and an accepted current owner."""
    if data.status != "published":
        return
    missing: list[str] = []
    # New products must first be saved so that Assets can be linked to them.
    if (
        product is None
        or db.scalar(
            select(DataProductAsset.asset_id)
            .where(DataProductAsset.data_product_id == product.id)
            .limit(1)
        )
        is None
    ):
        missing.append("Link at least one data asset to this data product.")
    # A changed owner must explicitly accept the nomination before the revised declaration is published.
    acknowledged = (
        product.ownership_acknowledged
        if product is not None
        and product.data_product_owner_id == data.data_product_owner_id
        else ownership_transfer.accepted_owner(product, data.data_product_owner_id)
        if product is not None
        else data.data_product_owner_id == current_user.id
    )
    if not acknowledged:
        missing.append(
            "The assigned data product owner must acknowledge ownership through My tasks."
        )
    if missing:
        raise HTTPException(
            status_code=422,
            detail="Cannot publish this data product. " + " ".join(missing),
        )


def create_data_product(
    data: DataProductWrite,
    db: Session,
    current_user: User,
    *,
    commit: bool = True,
    channel: Channel = "steward_ui",
    review_on_submit: bool = True,
) -> DataProduct:
    # Successor creation delegates before independent-family owner nomination rules are considered.
    if isinstance(data, DataProductCreate) and data.predecessor_id is not None:
        return successor_service.create_successor(
            data,
            db,
            current_user,
            channel=channel,
            commit=commit,
            review_on_submit=review_on_submit,
        )
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    if not policy.can_create_data_product(db, current_user, data.domain_id):
        raise HTTPException(
            status_code=403, detail="You cannot create a data product in this domain"
        )
    if (
        not policy.can_transfer_data_product_ownership(current_user)
        and data.data_product_owner_id != current_user.id
    ):
        raise HTTPException(
            status_code=403, detail="You can only assign yourself as data product owner"
        )
    if not policy.can_certify_data_product(current_user) and data.certification_status:
        raise HTTPException(
            status_code=403, detail="Only admins can certify data products"
        )
    validate_data_product_references(data, db)
    with publication_service.publication_operation(db):
        # No Product, ownership task or membership is staged before its destination permits creation.
        require_product_contribution(
            db, current_user, ContributionAction.CREATE, [data.domain_id]
        )
        outputs = (
            data.exposed_asset_ids if isinstance(data, DataProductCreate) else None
        )
        if data.status == "published" and not outputs:
            validate_publication(data, db, current_user)
        product = DataProduct(
            **data.model_dump(exclude={"exposed_asset_ids", "status"}),
            status="ideation" if data.status == "published" else data.status,
            ownership_acknowledged=data.data_product_owner_id == current_user.id,
            publication_method="steward_ui"
            if channel == "steward_ui"
            else "programmatic",
        )
        db.add(product)
        db.flush()
        if not product.ownership_acknowledged:
            db.add(
                DataProductOwnershipTaskRecord(
                    data_product_id=product.id,
                    data_product_owner_id=product.data_product_owner_id,
                    assigned_at=datetime.now(UTC).replace(tzinfo=None),
                )
            )
        for asset_id in outputs or []:
            link_asset(product.id, asset_id, db, current_user, commit=False)
        if data.status == "published":
            validate_publication(data, db, current_user, product)
            publication_service.publish_product_state(
                product, db, current_user, channel=channel
            )
        # Curated demo imports use the same validation without scheduling advisory reviews.
        if review_on_submit:
            enqueue_review(product, db, current_user)
        return commit_data_product(product, db, commit=commit)


def list_data_products(
    db: Session,
    current_user: User,
    offset: int = 0,
    limit: int = 100,
    tag_filter: TagFilter | None = None,
) -> list[DataProduct]:
    statement = select(DataProduct).order_by(DataProduct.id).offset(offset).limit(limit)
    # Tags narrow the existing catalogue before its original page boundary.
    if tag_filter and tag_filter.ids:
        statement = statement.where(
            tag_predicate(
                TagEntityType.DATA_PRODUCT, DataProduct.id.expression, tag_filter
            )
        )
    return list(db.scalars(statement).all())


def read_data_product(product_id: int, db: Session, current_user: User) -> DataProduct:
    product = get_data_product_or_404(product_id, db)
    record_marketplace_view("data_product", product.id, current_user, db)
    return product


def propose_owner_transfer(
    product_id: int, owner_id: int, db: Session, current_user: User
) -> DataProduct:
    # Repeated nomination never publishes an accepted transfer or changes a release.
    with publication_service.publication_operation(db):
        set_audit_actor(db, current_user)
        product = publication_service.lock_product(product_id, db)
        require_data_product_access(product, current_user, db)
        if owner_id == product.data_product_owner_id:
            raise HTTPException(422, "Choose a different Product Owner")
        ownership_transfer.propose_owner(product, owner_id, db, current_user)
        return commit_data_product(product, db)


def update_data_product(
    product_id: int,
    data: DataProductUpdate,
    db: Session,
    current_user: User,
    *,
    commit: bool = True,
    expected_revision: str | None = None,
    review_on_submit: bool = True,
) -> DataProduct:
    with publication_service.publication_operation(db):
        return _update_data_product(
            product_id,
            data,
            db,
            current_user,
            commit=commit,
            expected_revision=expected_revision,
            review_on_submit=review_on_submit,
        )


def _update_data_product(
    product_id: int,
    data: DataProductUpdate,
    db: Session,
    current_user: User,
    *,
    commit: bool = True,
    expected_revision: str | None = None,
    review_on_submit: bool = True,
) -> DataProduct:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    # Serialize owner transfers with acknowledgment so an old request cannot accept a new owner.
    product = publication_service.lock_product(product_id, db)
    require_data_product_access(product, current_user, db)
    # Check the editor's snapshot while holding the same locks as the metadata write.
    if expected_revision is not None:
        if not expected_revision:
            raise HTTPException(428, "Reload the Data Product before saving changes.")
        if expected_revision != f'"{product.last_updated.isoformat()}"':
            raise HTTPException(
                412, "This Data Product changed while you were editing."
            )
    # Compare against the submitted fields so a no-op save does not queue another review.
    previous = DataProductWrite.model_validate(product, from_attributes=True)
    state = DataProductWrite.model_validate(
        {
            **previous.model_dump(),
            **data.model_dump(
                exclude_unset=True,
                exclude={"publication_version", "clear_assets_for_format_change"},
            ),
        }
    )
    requested_status = state.status
    require_status_transition(product, requested_status, db)
    if state.domain_id != product.domain_id and not policy.can_manage_catalog_domain(
        db, current_user, state.domain_id
    ):
        raise HTTPException(
            status_code=403, detail="You cannot move this data product to that domain"
        )
    if (
        not policy.can_transfer_data_product_ownership(current_user)
        and state.data_product_owner_id != product.data_product_owner_id
    ):
        raise HTTPException(
            status_code=403, detail="Only admins can transfer data product ownership"
        )
    if (
        not policy.can_certify_data_product(current_user)
        and state.certification_status != product.certification_status
    ):
        raise HTTPException(
            status_code=403, detail="Only admins can change data product certification"
        )
    validate_data_product_references(state, db)
    # Check both sides before applying domain changes or generating a metadata-only release.
    require_product_contribution(
        db, current_user, ContributionAction.EDIT, [product.domain_id, state.domain_id]
    )
    published = has_publication_history(product, db)
    if state.data_format != product.data_format:
        if (
            published
            or product.predecessor_id is not None
            or db.scalar(
                select(DataProduct.id)
                .where(
                    DataProduct.family_id == product.family_id,
                    DataProduct.id != product.id,
                )
                .limit(1)
            )
            is not None
        ):
            raise HTTPException(409, "Data format is fixed for this product family")
        if (
            db.scalar(
                select(DataProductAsset.id)
                .where(DataProductAsset.data_product_id == product.id)
                .limit(1)
            )
            is not None
        ):
            if not data.clear_assets_for_format_change:
                raise HTTPException(
                    409,
                    "Confirm clearing selected assets before changing the data format",
                )
            stage_memberships(db, product, [], replace=True)
        product.data_format = state.data_format
    if published and state.data_product_owner_id != product.data_product_owner_id:
        # Keep the current release/owner authoritative until the new person explicitly accepts.
        if not ownership_transfer.accepted_owner(product, state.data_product_owner_id):
            if any(
                getattr(product, field) != getattr(state, field)
                for field in (
                    "name",
                    "definition",
                    "domain_id",
                    "type",
                    "update_frequency",
                    "status",
                    "icon",
                    "certification_status",
                )
            ):
                raise publication_service.invalid(
                    "Request the owner transfer separately, then acknowledge it before publishing other edits",
                    "OWNER_ACKNOWLEDGEMENT",
                    "/data_product_owner_id",
                    status=409,
                )
            ownership_transfer.propose_owner(
                product, state.data_product_owner_id, db, current_user
            )
            return commit_data_product(product, db, commit=commit)

    managed_changed = any(
        getattr(product, field) != getattr(state, field)
        for field in (
            "name",
            "definition",
            "type",
            "update_frequency",
            "data_product_owner_id",
            "domain_id",
        )
    )
    if published and managed_changed and requested_status != "published":
        raise publication_service.invalid(
            "Declaration-managed changes require publication before a lifecycle transition",
            "PUBLICATION_REQUIRED",
            status=409,
        )
    if product.publication_method == "programmatic" and (
        requested_status == "published" and (not published or managed_changed)
    ):
        raise HTTPException(
            409,
            "Programmatic products must use the validated declaration publication workflow",
        )
    if state.domain_id != product.domain_id:
        # Moving a draft Product must not leave its existing outputs in another governance domain.
        assets = list(
            db.scalars(
                select(Asset)
                .join(DataProductAsset, DataProductAsset.asset_id == Asset.id)
                .where(DataProductAsset.data_product_id == product.id)
                .order_by(Asset.id)
                .with_for_update(of=(Asset, DataProductAsset))
                .execution_options(populate_existing=True)
            )
        )
        require_asset_domain(db, state.domain_id, assets)
    validate_publication(state, db, current_user, product)
    if published and managed_changed:
        publication_service.publish_product_state(
            product, db, current_user, state=state, version=data.publication_version
        )
    else:
        product.name = state.name
        product.definition = state.definition
        product.type = state.type
        product.update_frequency = state.update_frequency
    product.icon = state.icon
    # Ordinary edits preserve a pending request; every actual transfer starts a fresh decision.
    if product.data_product_owner_id != state.data_product_owner_id:
        db.execute(
            update(DataProductOwnershipTaskRecord)
            .where(
                DataProductOwnershipTaskRecord.data_product_id == product.id,
                DataProductOwnershipTaskRecord.status == "pending",
            )
            .values(status="superseded")
        )
        product.ownership_acknowledged = False
        # A previous owner's motivation does not describe the new owner's commitment.
        product.ownership_acknowledgement_motivation = None
        if not product.ownership_acknowledged:
            db.add(
                DataProductOwnershipTaskRecord(
                    data_product_id=product.id,
                    data_product_owner_id=state.data_product_owner_id,
                    assigned_at=datetime.now(UTC).replace(tzinfo=None),
                )
            )
    product.data_product_owner_id = state.data_product_owner_id
    product.domain_id = state.domain_id
    product.certification_status = state.certification_status
    if not published and requested_status == "published":
        # Persist only the unpublished working state before generation; the release sets Published.
        db.flush()
        publication_service.publish_product_state(
            product, db, current_user, version=data.publication_version
        )
    else:
        product.status = requested_status
    if review_on_submit and previous != state:
        enqueue_review(product, db, current_user)
    return commit_data_product(product, db, commit=commit)


def _lock_product(product_id: int, db: Session) -> DataProduct:
    # Membership changes and deletion serialize with publication on the same major entry.
    try:
        # Seed/import callers disable autoflush; preserve their pending lifecycle changes before refresh.
        db.flush()
        product = db.get(
            DataProduct, product_id, with_for_update=True, populate_existing=True
        )
    except DatabaseError as exc:
        db.rollback()
        if sqlstate(exc) not in RETRYABLE_TRANSACTION_STATES:
            raise
        raise HTTPException(409, "Product changed concurrently; retry") from None
    if product is None:
        raise HTTPException(404, "Data product not found")
    return product


def delete_data_product(product_id: int, db: Session, current_user: User) -> None:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    if not policy.can_delete_data_product(current_user):
        raise HTTPException(
            status_code=403, detail="Only admins can delete data products"
        )
    product = _lock_product(product_id, db)
    # Deletion is an ordinary catalogue change, including for administrators and never-published drafts.
    require_product_contribution(
        db, current_user, ContributionAction.DELETE, [product.domain_id]
    )
    if has_publication_history(product, db):
        raise publication_service.invalid(
            "Published Product history cannot be deleted; retire the Product instead",
            "PUBLICATION_HISTORY_REQUIRED",
            status=409,
        )
    catalogue.entities_changed(
        db, [(SemanticEntity.DATA_PRODUCT, product.id)], deleted=True
    )
    # Lock and remove polymorphic Tag links before the existing physical deletion.
    delete_for_entities(db, "data_product", [product.id])
    delete_for_targets(db, ClassificationTargetType.DATA_PRODUCT, [product.id])
    # Explicit deletion releases each retained membership before removing the Product.
    try:
        lock_membership_assets(db, family_ids=[product.family_id])
    except DatabaseError as exc:
        db.rollback()
        if sqlstate(exc) not in RETRYABLE_TRANSACTION_STATES:
            raise
        raise HTTPException(
            409, "Asset membership changed concurrently; retry"
        ) from None
    db.execute(
        delete(DataProductAsset).where(DataProductAsset.data_product_id == product.id)
    )
    db.delete(product)
    commit_deletion(db, "Data product has dependent records and cannot be deleted")


def _require_product_manager(
    product_id: int, db: Session, current_user: User
) -> DataProduct:
    product = _lock_product(product_id, db)
    require_data_product_access(product, current_user, db)
    # Membership and Use Case links share the authoritative Product's contribution scope.
    require_product_contribution(
        db, current_user, ContributionAction.RELATIONSHIPS, [product.domain_id]
    )
    return product


def list_use_cases(
    product_id: int, db: Session, *, limit: int | None = None
) -> list[UseCase]:
    get_data_product_or_404(product_id, db)
    statement = (
        select(UseCase)
        .join(DataProductUseCase, DataProductUseCase.use_case_id == UseCase.id)
        .where(DataProductUseCase.data_product_id == product_id)
        .order_by(UseCase.name, UseCase.id)
    )
    if limit is not None:
        statement = statement.limit(limit)
    return list(db.scalars(statement))


def list_use_case_page(
    product_id: int, db: Session, actor: Principal, *, offset: int, limit: int
) -> tuple[list[UseCase], int]:
    """Count and page the same readable direct associations, including cross-domain human reads."""
    get_data_product_or_404(product_id, db)
    statement = (
        select(UseCase)
        .join(DataProductUseCase)
        .where(DataProductUseCase.data_product_id == product_id)
    )
    if isinstance(actor, AgentPrincipal):
        statement = statement.where(UseCase.domain_id == actor.domain_id)
    total = int(db.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    rows = list(
        db.scalars(
            statement.order_by(UseCase.name, UseCase.id).offset(offset).limit(limit)
        )
    )
    return rows, total


def link_use_case(
    product_id: int,
    use_case_id: int,
    db: Session,
    current_user: User,
    *,
    commit: bool = True,
) -> tuple[UseCase, bool]:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    _require_product_manager(product_id, db, current_user)
    use_case = db.get(UseCase, use_case_id)
    if use_case is None:
        raise HTTPException(status_code=404, detail="Use case not found")
    existing = db.scalar(
        select(DataProductUseCase).where(
            DataProductUseCase.data_product_id == product_id,
            DataProductUseCase.use_case_id == use_case_id,
        )
    )
    if existing is not None:
        return use_case, False
    db.add(DataProductUseCase(data_product_id=product_id, use_case_id=use_case_id))
    catalogue.entities_changed(
        db,
        [
            (SemanticEntity.DATA_PRODUCT, product_id),
            (SemanticEntity.USE_CASE, use_case_id),
        ],
    )
    if commit:
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=409, detail="Data product Use Case could not be linked"
            ) from None
    else:
        db.flush()
    return use_case, True


def unlink_use_case(
    product_id: int, use_case_id: int, db: Session, current_user: User
) -> None:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    _require_product_manager(product_id, db, current_user)
    link = db.scalar(
        select(DataProductUseCase).where(
            DataProductUseCase.data_product_id == product_id,
            DataProductUseCase.use_case_id == use_case_id,
        )
    )
    if link is None:
        raise HTTPException(
            status_code=404, detail="Data product Use Case link not found"
        )
    catalogue.entities_changed(
        db,
        [
            (SemanticEntity.DATA_PRODUCT, product_id),
            (SemanticEntity.USE_CASE, use_case_id),
        ],
    )
    db.delete(link)
    commit_deletion(db, "Data product Use Case link could not be deleted")


def _linked_asset_response(
    association: DataProductAsset,
) -> DataProductAssetResponse:
    asset = association.asset
    return DataProductAssetResponse(
        id=association.id,
        asset=AssetRead.model_validate(asset),
        asset_type_name=asset.asset_type.name,
        source_system_name=(
            asset.source_system.name if asset.source_system is not None else None
        ),
        sibling_data_products=[
            ProductMajorSummary(
                id=link.data_product.id,
                name=link.data_product.name,
                major_version=link.data_product.major_version,
                environment=link.data_product.environment,
                predecessor_id=link.data_product.predecessor_id,
                current_published_version=link.data_product.current_published_version,
                status=link.data_product.status,
            )
            for link in asset.data_product_associations
            if link.data_product_id != association.data_product_id
            and link.family_id == association.family_id
        ],
    )


def _assigned_product(
    db: Session, asset_id: int, product_id: int | None = None
) -> DataProductAsset | None:
    statement = select(DataProductAsset).where(DataProductAsset.asset_id == asset_id)
    if product_id is not None:
        statement = statement.order_by(
            (DataProductAsset.data_product_id == product_id).desc()
        )
    return db.scalar(
        statement.order_by(DataProductAsset.data_product_id).with_for_update()
    )


def _already_assigned_error(association: DataProductAsset) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "detail": "This data asset is already linked to another data product family",
            "code": "asset_already_assigned",
            "asset_id": association.asset_id,
        },
    )


def _lock_asset_for_membership(db: Session, asset_id: int) -> Asset | None:
    try:
        return db.get(
            Asset, asset_id, with_for_update={"of": Asset}, populate_existing=True
        )
    except DatabaseError as exc:
        db.rollback()
        if sqlstate(exc) not in RETRYABLE_TRANSACTION_STATES:
            raise
        raise HTTPException(
            status_code=409, detail="Asset membership changed concurrently; retry"
        ) from None


def link_asset(
    product_id: int,
    asset_id: int,
    db: Session,
    current_user: User,
    *,
    commit: bool = True,
) -> tuple[DataProductAssetResponse, bool]:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    product = _require_product_manager(product_id, db, current_user)
    if product.current_published_version is not None:
        raise HTTPException(
            409, "Versioned product membership must be changed through publication"
        ) from None
    if product.data_format == "unstructured":
        okf_assets.lock_claims(db)
    asset = _lock_asset_for_membership(db, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found")
    if product.data_format == "unstructured":
        okf_assets.require_bundle(db, asset, product.family_id)
    else:
        require_selectable_asset(asset)
    require_asset_domain(db, product.domain_id, [asset])
    if asset.product_family_id not in (None, product.family_id):
        raise HTTPException(
            409, "This data asset is already linked to another data product family"
        )

    existing = _assigned_product(db, asset_id, product.id)
    if existing is not None:
        if existing.data_product_id == product.id:
            return _linked_asset_response(existing), False
        if existing.family_id != product.family_id:
            raise _already_assigned_error(existing)
    if asset.status == "archived":
        raise HTTPException(
            status_code=422, detail="Asset is archived and cannot be linked"
        )

    association = DataProductAsset(
        data_product_id=product.id,
        asset_id=asset.id,
        family_id=product.family_id,
        asset=asset,
    )
    db.add(association)
    if not commit:
        db.flush()
        return _linked_asset_response(association), True
    try:
        db.commit()
    except DatabaseError as exc:
        db.rollback()
        if (
            not isinstance(exc, IntegrityError)
            and sqlstate(exc) not in INVARIANT_CONFLICT_STATES
        ):
            raise
        product = _require_product_manager(product_id, db, current_user)
        if product.current_published_version is not None:
            raise HTTPException(
                409, "Versioned product membership must be changed through publication"
            ) from None
        _lock_asset_for_membership(db, asset_id)
        existing = _assigned_product(db, asset_id, product.id)
        if existing is not None:
            if existing.data_product_id == product.id:
                return _linked_asset_response(existing), False
            if existing.family_id != product.family_id:
                raise _already_assigned_error(existing) from None
        raise HTTPException(
            status_code=409, detail="Data asset could not be linked"
        ) from None
    db.refresh(association)
    return _linked_asset_response(association), True


def unlink_asset(
    product_id: int,
    asset_id: int,
    db: Session,
    current_user: User,
) -> None:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    product = _require_product_manager(product_id, db, current_user)
    require_asset_removal_allowed(db, product)
    _lock_asset_for_membership(db, asset_id)
    association = db.scalar(
        select(DataProductAsset)
        .where(
            DataProductAsset.data_product_id == product.id,
            DataProductAsset.asset_id == asset_id,
        )
        .with_for_update()
    )
    if association is None:
        raise HTTPException(
            status_code=404, detail="Data product asset relationship not found"
        )
    db.delete(association)
    try:
        db.commit()
    except DatabaseError as exc:
        db.rollback()
        if (
            not isinstance(exc, IntegrityError)
            and sqlstate(exc) not in RETRYABLE_TRANSACTION_STATES
        ):
            raise
        raise HTTPException(
            status_code=409, detail="Data product asset could not be removed"
        ) from None


def list_linked_assets(
    product_id: int,
    db: Session,
    *,
    search: str,
    asset_type_id: int | None,
    source_system_id: int | None,
    status: AssetStatus | None,
    offset: int,
    limit: int,
) -> DataProductAssetPageResponse:
    product = get_data_product_or_404(product_id, db)
    protected = has_publication_history(product, db)
    conditions = [
        DataProductAsset.data_product_id == product_id,
        *asset_service.asset_search_conditions(
            asset_type_ids=[asset_type_id] if asset_type_id is not None else None,
            statuses=[status] if status is not None else None,
            source_system_ids=(
                [source_system_id] if source_system_id is not None else None
            ),
            search=search,
        ),
    ]
    total = (
        db.scalar(
            select(func.count(DataProductAsset.id))
            .join(Asset, DataProductAsset.asset_id == Asset.id)
            .where(*conditions)
            .execution_options(include_excluded_assets=True)
        )
        or 0
    )
    associations = db.scalars(
        select(DataProductAsset)
        .join(Asset, DataProductAsset.asset_id == Asset.id)
        .where(*conditions)
        # Reuse the filtered Asset join for response fields instead of joining the catalogue twice.
        .options(
            contains_eager(DataProductAsset.asset).joinedload(Asset.asset_type),
            contains_eager(DataProductAsset.asset).joinedload(Asset.source_system),
            contains_eager(DataProductAsset.asset)
            .selectinload(Asset.data_product_associations)
            .joinedload(DataProductAsset.data_product),
        )
        .order_by(Asset.name, Asset.id)
        .offset(offset)
        .limit(limit)
        .execution_options(include_excluded_assets=True)
    ).all()
    return DataProductAssetPageResponse(
        items=[_linked_asset_response(row) for row in associations],
        total=total,
        removal_allowed=not protected,
        removal_blocked_reason=REMOVAL_FORBIDDEN_REASON if protected else None,
        publication_required=protected,
    )


def list_available_assets(
    product_id: int | None,
    db: Session,
    *,
    search: str,
    asset_type_id: int | None,
    source_system_id: int | None,
    status: AssetStatus | None,
    offset: int,
    limit: int,
    domain_id: int | None = None,
    include_sources: bool = False,
    available_only: bool = False,
    data_format: okf_assets.DataFormat | None = None,
) -> AvailableDataProductAssetPageResponse:
    product = (
        get_data_product_or_404(product_id, db) if product_id is not None else None
    )
    # Saved Products use their authoritative domain; new Products require an explicit choice.
    target_domain_id = product.domain_id if product is not None else domain_id
    unstructured = (
        product.data_format if product is not None else data_format
    ) == "unstructured"
    memberships = select(DataProductAsset.id).where(
        DataProductAsset.asset_id == Asset.id
    )
    conditions = [
        Asset.effective_domain_id == target_domain_id
        if target_domain_id is not None
        else false(),
        Asset.status != "archived",
        okf_assets.eligible()
        if unstructured
        else Asset.asset_type.has(AssetType.code == SELECTABLE_ASSET_TYPE),
    ]
    if product is None:
        membership_allowed = Asset.product_family_id.is_(None) & ~memberships.exists()
    else:
        conditions.append(
            ~memberships.where(DataProductAsset.data_product_id == product_id).exists()
        )
        membership_allowed = (
            or_(
                Asset.product_family_id.is_(None),
                Asset.product_family_id == product.family_id,
            )
            & ~memberships.join(DataProduct)
            .where(DataProduct.family_id != product.family_id)
            .exists()
        )
    if unstructured:
        membership_allowed = membership_allowed & ~okf_assets.conflicting_claim(
            family_id=product.family_id if product else None
        )
    # Facet the whole candidate domain, not the current page or search.
    sources = (
        [
            ProductAssetSource(id=id_, name=name, source_type=source_type)
            for id_, name, source_type in db.execute(
                select(SourceSystem.id, SourceSystem.name, SourceSystem.source_type)
                .where(
                    SourceSystem.id.in_(
                        select(Asset.source_system_id).where(*conditions)
                    )
                )
                .order_by(SourceSystem.name, SourceSystem.id)
            )
        ]
        if include_sources
        else None
    )
    conditions.extend(
        asset_service.asset_search_conditions(
            asset_type_ids=[asset_type_id] if asset_type_id is not None else None,
            statuses=[status] if status is not None else None,
            source_system_ids=(
                [source_system_id] if source_system_id is not None else None
            ),
            search="" if unstructured else search,
        )
    )
    if unstructured and search.strip():
        term = search.strip().removeprefix("/Volumes/")
        encoded = quote(term, safe="/.")
        portable = func.replace(
            okf_assets.relative_locator(Asset.external_qualified_name), ":volume:", ""
        )
        dotted = func.regexp_replace(portable, r"^([^/]+)/([^/]+)/", r"\1.\2.")
        conditions.append(
            or_(
                Asset.name.collate("C").icontains(term, autoescape=True),
                portable.icontains(encoded, autoescape=True),
                dotted.icontains(encoded, autoescape=True),
                Asset.external_qualified_name.collate("C").icontains(
                    term, autoescape=True
                ),
            )
        )
    # Show other families' allocations by default, using the same rule for the optional filter.
    if available_only:
        conditions.append(membership_allowed)
    total = db.scalar(select(func.count(Asset.id)).where(*conditions)) or 0
    assets = db.execute(
        select(Asset, membership_allowed.label("membership_allowed"))
        .where(*conditions)
        .options(
            joinedload(Asset.asset_type),
            joinedload(Asset.source_system),
        )
        .order_by(Asset.name, Asset.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return AvailableDataProductAssetPageResponse(
        items=[
            AvailableDataProductAssetResponse(
                **AssetRead.model_validate(asset).model_dump(),
                membership_allowed=allowed,
                marker_files=list(okf_assets.MARKERS) if unstructured else None,
                assigned_product_family_id=asset.product_family_id
                if unstructured
                else None,
                source_system_type=asset.source_system.source_type
                if unstructured and asset.source_system
                else None,
                bundle_location=okf_assets.bundle_location(
                    asset.external_qualified_name
                )
                if unstructured
                else None,
                asset_type_name=asset.asset_type.name,
                source_system_name=(
                    asset.source_system.name
                    if asset.source_system is not None
                    else None
                ),
            )
            for asset, allowed in assets
        ],
        total=total,
        sources=sources,
    )


def _present_business_term_link(
    link: DataProductBusinessTerm, term: BusinessTerm
) -> DataProductBusinessTermResponse:
    return DataProductBusinessTermResponse(
        id=link.id,
        data_product_id=link.data_product_id,
        business_term_id=term.id,
        business_term_name=term.name,
        business_term_definition=term.definition,
        glossary_id=term.glossary_id,
        state=link.state,
        pending_retirement=link.pending_retirement,
        introduced_revision_id=link.introduced_revision_id,
        retired_revision_id=link.retired_revision_id,
        created_by_user_id=link.created_by_user_id,
        updated_by_user_id=link.updated_by_user_id,
        row_version=link.row_version,
        created_at=link.created_at,
        updated_at=link.updated_at,
    )


def available_business_terms(
    product_id: int, db: Session, actor: User, *, offset: int, limit: int
) -> list[BusinessTerm]:
    # Filter by the saved Product domain and Glossary visibility before pagination.
    product = get_data_product_or_404(product_id, db)
    statement = glossary_repository.restrict_to_visible(
        select(BusinessTerm)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .where(
            Glossary.domain_id == product.domain_id,
            BusinessTerm.archived.is_(False),
            BusinessTerm.published_revision_id.is_not(None),
        ),
        actor,
    )
    return list(
        db.scalars(statement.order_by(BusinessTerm.id).offset(offset).limit(limit))
    )


def list_business_term_links(
    product_id: int,
    db: Session,
    current_user: Principal,
    *,
    include_retired: bool = False,
    limit: int | None = None,
) -> list[DataProductBusinessTermResponse]:
    # Keep legacy list callers on the same eligibility query as bounded MCP pages.
    statement = _business_term_link_statement(
        product_id, db, current_user, include_retired=include_retired
    )
    statement = statement.options(
        joinedload(DataProductBusinessTerm.business_term)
    ).order_by(DataProductBusinessTerm.id)
    if limit is not None:
        statement = statement.limit(limit)
    return [
        _present_business_term_link(link, link.business_term)
        for link in db.scalars(statement)
    ]


def _business_term_link_statement(
    product_id: int,
    db: Session,
    actor: Principal,
    *,
    include_retired: bool = False,
):
    """Share established visibility and manager lifecycle rules across list and page reads."""
    get_data_product_or_404(product_id, db)
    manager = or_(
        literal(policy.is_admin(actor)),
        responsibility_in_domain(actor, Glossary.domain_id.expression),
    )
    managed_states = ["draft", "retired"] if include_retired else ["draft"]
    eligible = or_(
        (DataProductBusinessTerm.state == "published")
        & (BusinessTerm.archived.is_(False) | manager),
        manager & DataProductBusinessTerm.state.in_(managed_states),
    )
    return glossary_repository.restrict_to_visible(
        select(DataProductBusinessTerm)
        .join(BusinessTerm, BusinessTerm.id == DataProductBusinessTerm.business_term_id)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .where(DataProductBusinessTerm.data_product_id == product_id, eligible),
        actor,
    )


def list_business_term_link_page(
    product_id: int,
    db: Session,
    actor: Principal,
    *,
    include_retired: bool = False,
    offset: int = 0,
    limit: int | None = None,
) -> tuple[list[DataProductBusinessTermResponse], int]:
    """Count only readable links before applying the requested stable offset and limit."""
    statement = _business_term_link_statement(
        product_id, db, actor, include_retired=include_retired
    )
    total = int(db.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    statement = (
        statement.options(joinedload(DataProductBusinessTerm.business_term))
        .order_by(DataProductBusinessTerm.id)
        .offset(offset)
    )
    if limit is not None:
        statement = statement.limit(limit)
    return [
        _present_business_term_link(link, link.business_term)
        for link in db.scalars(statement)
    ], total


def _load_managed_link_context(
    product_id: int,
    term_id: int,
    db: Session,
    current_user: User,
) -> tuple[DataProduct, BusinessTerm]:
    # Preserve the caller's transaction: a denied link must not commit earlier staged work.
    product = get_data_product_or_404(product_id, db)
    term = business_term_repository.lock_term(db, term_id)
    if term is None:
        raise HTTPException(status_code=404, detail="Business term not found")
    glossary_service.get_readable_glossary(db, term.glossary_id, current_user)
    business_term_service.require_manage(db, term, current_user)
    business_term_service.require_active(term)
    # Term governance remains the existing authority for this shared assertion; restrict its Product side as well.
    product = db.get(
        DataProduct, product_id, with_for_update=True, populate_existing=True
    )
    if product is None:
        raise HTTPException(404, "Data product not found")
    require_product_contribution(
        db, current_user, ContributionAction.RELATIONSHIPS, [product.domain_id]
    )
    return product, term


def _find_product_term_link(
    db: Session, product_id: int, term_id: int, *, lock: bool = False
) -> DataProductBusinessTerm | None:
    statement = select(DataProductBusinessTerm).where(
        DataProductBusinessTerm.data_product_id == product_id,
        DataProductBusinessTerm.business_term_id == term_id,
    )
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    return db.scalar(statement)


def _commit_business_term_link(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Data Product and Business Term relationship could not be saved",
        ) from None


def link_business_term(
    product_id: int,
    term_id: int,
    db: Session,
    current_user: User,
    *,
    commit: bool = True,
) -> tuple[DataProductBusinessTermResponse, bool]:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    product, term = _load_managed_link_context(product_id, term_id, db, current_user)
    # Link proposals and idempotent retries obey the same exact-domain boundary.
    require_term_domain(db, term, product.id)
    link = _find_product_term_link(db, product.id, term.id, lock=True)
    if link is not None and link.state != "retired":
        return _present_business_term_link(link, term), False

    business_term_service.ensure_working_revision(
        db, term, current_user, "Data Product relationship change"
    )
    if link is None:
        link = DataProductBusinessTerm(
            data_product_id=product.id,
            business_term_id=term.id,
            state="draft",
            pending_retirement=False,
            created_by_user_id=current_user.id,
            updated_by_user_id=current_user.id,
            row_version=1,
        )
        db.add(link)
    else:
        link.state = "draft"
        link.pending_retirement = False
        link.updated_by_user_id = current_user.id
        link.row_version += 1
    db.flush()
    if commit:
        _commit_business_term_link(db)
    db.refresh(link)
    return _present_business_term_link(link, term), True


def unlink_business_term(
    product_id: int,
    term_id: int,
    db: Session,
    current_user: User,
    expected_version: int | None,
) -> None:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    product, term = _load_managed_link_context(product_id, term_id, db, current_user)
    link = _find_product_term_link(db, product.id, term.id, lock=True)
    if link is None or link.state == "retired":
        raise HTTPException(
            status_code=404, detail="Data Product Business Term relationship not found"
        )
    check_row_version(link.row_version, expected_version, "relationship")
    business_term_service.ensure_working_revision(
        db, term, current_user, "Data Product relationship change"
    )
    if link.state == "draft":
        db.delete(link)
    elif link.pending_retirement:
        raise HTTPException(
            status_code=409, detail="Relationship retirement is already requested"
        )
    else:
        link.pending_retirement = True
        link.updated_by_user_id = current_user.id
        link.row_version += 1
    _commit_business_term_link(db)


def restore_business_term_link(
    product_id: int,
    term_id: int,
    db: Session,
    current_user: User,
    expected_version: int | None,
) -> DataProductBusinessTermResponse:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    product, term = _load_managed_link_context(product_id, term_id, db, current_user)
    # Cancelling retirement retains the link, so current domain ownership still applies.
    require_term_domain(db, term, product.id)
    link = _find_product_term_link(db, product.id, term.id, lock=True)
    if link is None or link.state != "published" or not link.pending_retirement:
        raise HTTPException(
            status_code=404,
            detail="Pending Data Product Business Term retirement not found",
        )
    check_row_version(link.row_version, expected_version, "relationship")
    business_term_service.ensure_working_revision(
        db, term, current_user, "Data Product relationship change"
    )
    link.pending_retirement = False
    link.updated_by_user_id = current_user.id
    link.row_version += 1
    _commit_business_term_link(db)
    db.refresh(link)
    return _present_business_term_link(link, term)


def list_ownership_tasks(
    db: Session,
    current_user: User,
    offset: int,
    limit: int,
    status: Literal["open", "completed"] = "open",
) -> DataProductOwnershipTaskPage:
    task_status = "pending" if status == "open" else "completed"
    filters = [
        DataProductOwnershipTaskRecord.data_product_owner_id == current_user.id,
        DataProductOwnershipTaskRecord.status == task_status,
    ]
    if status == "open":
        filters.extend(
            (
                or_(
                    (DataProduct.data_product_owner_id == current_user.id)
                    & DataProduct.ownership_acknowledged.is_(False),
                    (DataProduct.pending_data_product_owner_id == current_user.id)
                    & DataProduct.pending_owner_acknowledged.is_(False),
                ),
            )
        )
    statement = (
        select(
            DataProductOwnershipTaskRecord.id.label("task_id"),
            DataProduct.id,
            DataProduct.name,
            Domain.name.label("domain_name"),
            DataProductOwnershipTaskRecord.status,
            DataProductOwnershipTaskRecord.assigned_at,
            DataProductOwnershipTaskRecord.completed_at,
        )
        .join(
            DataProduct,
            DataProduct.id == DataProductOwnershipTaskRecord.data_product_id,
        )
        .join(Domain, Domain.id == DataProduct.domain_id)
        .where(*filters)
    )
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = db.execute(
        statement.order_by(
            DataProductOwnershipTaskRecord.completed_at.desc(),
            DataProductOwnershipTaskRecord.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )
    return DataProductOwnershipTaskPage(
        items=[
            DataProductOwnershipTask.model_validate(dict(row._mapping)) for row in rows
        ],
        total=total,
    )


def summarize_ownership_tasks(
    db: Session, current_user: User
) -> DataProductOwnershipTaskSummary:
    # Keep open ownership requests aligned with the current assignment and completed history actor-scoped.
    row = db.execute(
        select(
            func.count(
                case(
                    (
                        (DataProductOwnershipTaskRecord.status == "pending")
                        & or_(
                            (DataProduct.data_product_owner_id == current_user.id)
                            & DataProduct.ownership_acknowledged.is_(False),
                            (
                                DataProduct.pending_data_product_owner_id
                                == current_user.id
                            )
                            & DataProduct.pending_owner_acknowledged.is_(False),
                        ),
                        1,
                    )
                )
            ).label("open"),
            func.count(
                case((DataProductOwnershipTaskRecord.status == "completed", 1))
            ).label("completed"),
        )
        .select_from(DataProductOwnershipTaskRecord)
        .join(
            DataProduct,
            DataProduct.id == DataProductOwnershipTaskRecord.data_product_id,
        )
        .where(DataProductOwnershipTaskRecord.data_product_owner_id == current_user.id)
    ).one()
    return DataProductOwnershipTaskSummary.model_validate(dict(row._mapping))


def acknowledge_ownership(
    product_id: int,
    data: DataProductOwnershipAcknowledgement,
    db: Session,
    current_user: User,
) -> DataProduct:
    # Acceptance and an application's first-major release succeed or roll back together.
    with publication_service.publication_operation(db):
        product = publication_service.lock_product(product_id, db)
        pending_transfer = product.pending_data_product_owner_id == current_user.id
        if not policy.can_acknowledge_data_product_ownership(product, current_user):
            raise HTTPException(
                status_code=403,
                detail="Only the assigned owner can acknowledge ownership",
            )
        if (
            product.pending_owner_acknowledged
            if pending_transfer
            else product.ownership_acknowledged
        ):
            raise HTTPException(
                status_code=409, detail="Ownership has already been acknowledged"
            )
        # Acceptance may publish an application major, so refuse before changing acknowledgements or tasks.
        require_product_contribution(
            db, current_user, ContributionAction.OWNERSHIP, [product.domain_id]
        )
        set_audit_actor(db, current_user)
        task = db.scalar(
            select(DataProductOwnershipTaskRecord)
            .where(
                DataProductOwnershipTaskRecord.data_product_id == product.id,
                DataProductOwnershipTaskRecord.data_product_owner_id == current_user.id,
                DataProductOwnershipTaskRecord.status == "pending",
            )
            .order_by(DataProductOwnershipTaskRecord.id.desc())
            .with_for_update()
        )
        if task is None:
            task = DataProductOwnershipTaskRecord(
                data_product_id=product.id,
                data_product_owner_id=current_user.id,
                assigned_at=None,
            )
            db.add(task)
        task.status = "completed"
        task.completed_at = datetime.now(UTC).replace(tzinfo=None)
        task.motivation = data.motivation
        if pending_transfer:
            # Existing major owner transfers still require their separately validated minor release.
            product.pending_owner_acknowledged = True
        else:
            product.ownership_acknowledged = True
            product.ownership_acknowledgement_motivation = data.motivation
            application_service.publish_acknowledged_major(product, db, current_user)
        return commit_data_product(product, db)
