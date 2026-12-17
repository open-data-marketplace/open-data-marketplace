"""Standard creation adapts to the existing checked major-proposal workflow."""

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from app.authorization import policy
from app.authorization.domain_scope import PUBLICATION_ROLES
from app.data_products import publication_service as publishing
from app.data_products.model import DataProduct, DataProductRelease
from app.data_products.publication_schemas import Channel, UiPublicationRequest
from app.data_products.review import enqueue_review
from app.data_products.schemas import (
    DataProductCreate,
    DataProductPredecessorChoice,
    DataProductPredecessorPage,
)
from app.domains.model import Domain
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User


def list_predecessors(
    db: Session, actor: User, *, search: str, offset: int, limit: int
) -> DataProductPredecessorPage:
    # Filter publication authority and immediate-successor conflicts before applying bounded pagination.
    successor = aliased(DataProduct)
    conditions = [
        DataProduct.current_published_version.is_not(None),
        User.is_disabled.is_(False),
        ~select(successor.id)
        .where(
            successor.family_id == DataProduct.family_id,
            successor.environment == DataProduct.environment,
            successor.major_version == DataProduct.major_version + 1,
        )
        .exists(),
    ]
    if not policy.is_admin(actor):
        conditions.append(
            DataProduct.domain_id.in_(
                select(UserDomainResponsibility.domain_id).where(
                    UserDomainResponsibility.user_id == actor.id,
                    UserDomainResponsibility.role.in_(PUBLICATION_ROLES),
                )
            )
        )
    if search.strip():
        conditions.append(
            or_(
                DataProduct.name.contains(search.strip(), autoescape=True),
                Domain.name.contains(search.strip(), autoescape=True),
            )
        )
    query = (
        select(DataProduct, Domain.name)
        .join(Domain, Domain.id == DataProduct.domain_id)
        .join(User, User.id == DataProduct.data_product_owner_id)
        .join(
            DataProductRelease,
            (DataProductRelease.data_product_id == DataProduct.id)
            & (DataProductRelease.version == DataProduct.current_published_version),
        )
        .where(*conditions)
    )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(DataProduct.name, DataProduct.id).offset(offset).limit(limit)
    )
    items = []
    for product, domain_name in rows:
        # The release join excludes working entries; keep the response's published version explicit.
        assert product.current_published_version is not None
        items.append(
            DataProductPredecessorChoice(
                id=product.id,
                name=product.name,
                current_published_version=product.current_published_version,
                proposed_version=publishing.next_major_version(product),
                domain_id=product.domain_id,
                domain_name=domain_name,
                environment=product.environment,
            )
        )
    return DataProductPredecessorPage(
        items=items, total=total, offset=offset, limit=limit
    )


def create_successor(
    data: DataProductCreate,
    db: Session,
    actor: User,
    *,
    channel: Channel,
    commit: bool,
    review_on_submit: bool = True,
) -> DataProduct:
    # Selecting a predecessor stages the established Build proposal; publication still requires fresh acknowledgement.
    assert data.predecessor_id is not None
    with publishing.publication_operation(db):
        predecessor = publishing.require_successor_predecessor(
            data.predecessor_id, db, actor
        )
        if "status" in data.model_fields_set and data.status != "build":
            raise publishing.invalid(
                "Create a Build proposal, obtain its owner acknowledgement, then publish its validated declaration.",
                "SUCCESSOR_PROPOSAL_REQUIRED",
                "/status",
                status=409,
            )
        for field in ("domain_id", "data_product_owner_id", "type", "update_frequency"):
            if getattr(data, field) != getattr(predecessor, field):
                raise publishing.invalid(
                    "The successor uses its predecessor’s domain, owner, type and update frequency.",
                    "TARGET_IDENTITY",
                    f"/{field}",
                )
        if (
            "data_format" in data.model_fields_set
            and data.data_format != predecessor.data_format
        ):
            raise publishing.invalid(
                "The successor inherits its predecessor’s data format",
                "TARGET_IDENTITY",
                "/data_format",
            )
        if data.certification_status:
            raise publishing.invalid(
                "A new major starts uncertified; certification and approvals are not copied.",
                "SUCCESSOR_PROPOSAL_REQUIRED",
                "/certification_status",
            )
        proposal = UiPublicationRequest(
            version=publishing.next_major_version(predecessor),
            new_major=True,
            name=data.name,
            purpose=data.definition,
            exposed_asset_ids=data.exposed_asset_ids,
        )
        preview = publishing.validate_ui_publication(
            predecessor.id, proposal, db, actor
        )
        created = publishing.create_ui_major_proposal(
            predecessor.id,
            proposal.model_copy(
                update={
                    "confirmed": True,
                    "expected_revision": preview.expected_revision,
                }
            ),
            db,
            actor,
            channel=channel,
            commit=False,
            review_on_submit=False,
        )
        product = db.get(DataProduct, created.id)
        assert product is not None
        product.icon = data.icon
        # Review the final proposal after applying its caller-supplied icon.
        if review_on_submit:
            enqueue_review(product, db, actor)
        if commit:
            db.commit()
            db.refresh(product)
        else:
            db.flush()
        return product
