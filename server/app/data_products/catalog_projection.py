"""Bulk catalogue metadata preserves family visibility and authoritative action boundaries."""

from collections.abc import Sequence

from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.orm import Session

from app.authorization import policy
from app.authorization.domain_scope import GOVERNANCE_ROLES, PUBLICATION_ROLES
from app.classifications import repository as classification_repository
from app.classifications.definitions import ClassificationTargetType
from app.classifications.schemas import TargetReference
from app.classifications.service import calculate, load_graph
from app.data_products.detail_schemas import ProductMajorSummary
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.data_use_contracts.models import DataUseContractDataProduct
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User


def effective_codes(db: Session, ids: Sequence[int]) -> dict[int, str]:
    # The shared inheritance engine supplies confidentiality; an absent assignment never means Public.
    result: dict[int, str] = {}
    for start in range(0, len(ids), 100):
        targets = {
            TargetReference(
                target_type=ClassificationTargetType.DATA_PRODUCT, target_id=identity
            )
            for identity in ids[start : start + 100]
        }
        nodes, edges = load_graph(db, targets, reverse=True)
        resolved = calculate(
            nodes, edges, classification_repository.direct_assignments(db, nodes)
        )
        result.update(
            {target.target_id: resolved[target].level.code for target in targets}
        )
    return result


def row_metadata(
    db: Session,
    products: Sequence[DataProduct],
    visible_ids: set[int],
    actor: User | None,
) -> dict[int, dict[str, object]]:
    # Fetch scalar release evidence only: YAML, schema snapshots and per-row detail services stay out of list loading.
    ids = [p.id for p in products]
    if not ids:
        return {}
    counts = dict(
        db.execute(
            select(DataProductAsset.data_product_id, func.count())
            .where(DataProductAsset.data_product_id.in_(ids))
            .group_by(DataProductAsset.data_product_id)
        ).all()
    )
    releases = list(
        db.execute(
            select(
                DataProductRelease.data_product_id,
                DataProductRelease.id,
                DataProductRelease.version,
                or_(
                    DataProductRelease.declaration_yaml.is_not(None),
                    DataProductRelease.original_submitted_yaml.is_not(None),
                ),
            ).where(
                tuple_(
                    DataProductRelease.data_product_id, DataProductRelease.version
                ).in_(
                    {
                        (p.id, p.current_published_version)
                        for p in products
                        if p.current_published_version is not None
                    }
                )
            )
        )
    )
    history = set(
        db.scalars(
            select(DataProductRelease.data_product_id)
            .where(DataProductRelease.data_product_id.in_(ids))
            .distinct()
        )
    )
    current = {(row[0], row[2]): (row[1], row[3]) for row in releases}
    predecessors = {
        p.id: p
        for p in db.scalars(
            select(DataProduct).where(
                DataProduct.id.in_(
                    {
                        p.predecessor_id
                        for p in products
                        if p.predecessor_id in visible_ids
                    }
                )
            )
        )
    }
    # Hidden siblings may block a conflicting creation/deletion, but their identities and counts are never returned.
    versions = set(
        db.execute(
            select(
                DataProduct.family_id,
                DataProduct.environment,
                DataProduct.major_version,
            ).where(
                tuple_(DataProduct.family_id, DataProduct.environment).in_(
                    {(p.family_id, p.environment) for p in products}
                )
            )
        ).all()
    )
    dependencies = set(
        identity
        for identity in db.scalars(
            select(DataUseContractDataProduct.data_product_id).where(
                DataUseContractDataProduct.data_product_id.in_(ids)
            )
        )
        if identity is not None
    )
    dependencies.update(
        identity
        for identity in db.scalars(
            select(DataProduct.predecessor_id).where(
                DataProduct.predecessor_id.in_(ids)
            )
        )
        if identity is not None
    )
    roles = (
        list(
            db.execute(
                select(
                    UserDomainResponsibility.domain_id, UserDomainResponsibility.role
                ).where(UserDomainResponsibility.user_id == actor.id)
            )
        )
        if actor is not None and not actor.is_disabled
        else []
    )
    admin = actor is not None and not actor.is_disabled and policy.is_admin(actor)
    editable = {domain for domain, role in roles if role in GOVERNANCE_ROLES}
    publishable = {domain for domain, role in roles if role in PUBLICATION_ROLES}
    result = {}
    for product in products:
        previous = (
            predecessors.get(product.predecessor_id)
            if product.predecessor_id is not None
            else None
        )
        release = (
            current.get((product.id, product.current_published_version))
            if product.current_published_version is not None
            else None
        )
        # The same pointer-or-release history rule protects deletion even when an artifact is unavailable.
        published_before = (
            product.current_published_version is not None or product.id in history
        )
        result[product.id] = {
            "environment": product.environment,
            "asset_count": int(counts.get(product.id, 0)),
            "predecessor_id": previous.id if previous else None,
            "predecessor": ProductMajorSummary(
                id=previous.id,
                name=previous.name,
                major_version=previous.major_version,
                environment=previous.environment,
                predecessor_id=previous.predecessor_id
                if previous.predecessor_id in visible_ids
                else None,
                current_published_version=previous.current_published_version,
                status=previous.status,
            )
            if previous
            else None,
            "current_release_id": release[0] if release else None,
            "declaration_available": bool(release[1])
            if release
            else (False if product.status == "published" or published_before else None),
            "can_view_declaration": actor is not None
            and not actor.is_disabled
            and (published_before or product.status == "published"),
            "can_edit": admin or product.domain_id in editable,
            "can_delete": admin
            and not published_before
            and product.id not in dependencies,
            "can_create_major": (admin or product.domain_id in publishable)
            and product.current_published_version is not None
            and (product.family_id, product.environment, product.major_version + 1)
            not in versions,
        }
    return result
