"""Public inheritance explanations use the same classification rules as signed-in reads."""

from sqlalchemy import BigInteger, func, literal, select, type_coerce
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.classifications import repository
from app.classifications.definitions import ClassificationTargetType as Kind
from app.classifications.schemas import (
    ClassificationTargetSummary,
    EffectiveClassification,
    TargetReference,
)
from app.classifications.service import calculate, describe_classifications, load_graph
from app.critical_data_elements.model import CriticalDataElement
from app.discovery.visibility import MODELS, PublicVisibility


def public_summaries(
    db: Session, targets: set[TargetReference], visibility: PublicVisibility
) -> dict[TargetReference, ClassificationTargetSummary]:
    # Project only public names and physical kinds; CDEs use published Term wording, never working drafts.
    summaries = {}
    for kind in Kind:
        identities = [
            target.target_id for target in targets if target.target_type == kind
        ]
        if not identities:
            continue
        model = MODELS[kind.value.lower()]
        name = (
            model.name
            if kind != Kind.CRITICAL_DATA_ELEMENT
            else BusinessTermRevision.name
        )
        if kind == Kind.DATA_ASSET:
            name = func.coalesce(
                func.nullif(func.trim(Asset.display_name), ""), Asset.name
            )
        statement = select(
            model.id,
            name,
            AssetType.code if kind == Kind.DATA_ASSET else literal(None),
        ).select_from(model)
        if kind == Kind.DATA_ASSET:
            statement = statement.join(AssetType, AssetType.id == Asset.asset_type_id)
        elif kind == Kind.CRITICAL_DATA_ELEMENT:
            # Anonymous CDE labels match public Term wording without disclosing private Domain context.
            statement = statement.join(
                BusinessTerm, BusinessTerm.id == CriticalDataElement.business_term_id
            ).join(
                BusinessTermRevision,
                BusinessTermRevision.id == BusinessTerm.effective_published_revision_id,
            )
        for identity, label, asset_type in db.execute(
            statement.where(
                # The API accepts 64-bit identities even where an entity uses a narrower database key.
                type_coerce(model.id, BigInteger).in_(identities),
                visibility.clause(kind.value.lower()),
            )
        ):
            target = TargetReference(target_type=kind, target_id=identity)
            summaries[target] = ClassificationTargetSummary(
                **target.model_dump(), target_name=label, asset_type=asset_type
            )
    return summaries


def public_effective_classifications(
    db: Session, targets: list[TargetReference], visibility: PublicVisibility
) -> list[EffectiveClassification]:
    # Omit hidden requested targets, but retain hidden ancestors while calculating the winning level.
    requested = public_summaries(db, set(targets), visibility)
    visible_targets = [target for target in targets if target in requested]
    if not visible_targets:
        return []
    nodes, edges = load_graph(db, set(visible_targets), reverse=True)
    direct = repository.direct_assignments(db, nodes)
    resolved = calculate(nodes, edges, direct)
    readable = public_summaries(db, nodes, visibility)
    return describe_classifications(
        visible_targets, resolved, direct, readable, include_assignment_ids=False
    )
