"""Allowlisted Collection and logical metadata, partitioned by semantic level."""

import json
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
    require_resource_contribution,
)
from app.business_terms.models.term import BusinessTerm
from app.glossaries.ai_mapping.context import checked_glossary, domain_context
from app.glossaries.collection_mapping.schemas import LogicalKind
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_read_options
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
)
from app.users.model import User

Target = tuple[LogicalKind, int]
Pair = tuple[int, LogicalKind, int]


@dataclass
class CollectionContext:
    collection: dict[str, object]
    model: dict[str, object]
    terms: dict[int, dict[str, object]]
    concepts: dict[Target, dict[str, object]]


def checked_model(db: Session, model_id: int) -> LogicalDataModel:
    model = db.scalar(
        select(LogicalDataModel).where(
            LogicalDataModel.id == model_id, LogicalDataModel.status == "published"
        )
    )
    if model is None:
        raise HTTPException(422, "Choose an available published Logical Data Model.")
    return model


def require_generation(
    db: Session, glossary_id: int, model_id: int, actor: User
) -> None:
    # Proposed business representations affect the Collection and the selected Model scope.
    db.get(
        Glossary, glossary_id, with_for_update={"of": Glossary}, populate_existing=True
    )
    glossary = checked_glossary(db, glossary_id, actor)
    db.get(
        LogicalDataModel,
        model_id,
        with_for_update={"of": LogicalDataModel},
        populate_existing=True,
    )
    model = checked_model(db, model_id)
    require_resource_contribution(db, actor, glossary, CA.GENERATE)
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.GENERATE,
        scopes=[ContributionScope(CS.LOGICAL_MAPPING, model.data_domain_id)],
    )


def build_context(
    db: Session, glossary_id: int, model_id: int, actor: User
) -> CollectionContext:
    glossary = checked_glossary(db, glossary_id, actor)
    model = checked_model(db, model_id)
    require_generation(db, glossary_id, model_id, actor)
    terms = list(
        db.scalars(
            select(BusinessTerm)
            .options(reference_read_options(actor))
            .where(
                BusinessTerm.glossary_id == glossary_id,
                BusinessTerm.current.is_(True),
                BusinessTerm.archived.is_(False),
                BusinessTerm.kind.in_(["business_object", "business_attribute"]),
            )
            .order_by(BusinessTerm.id)
        ).unique()
    )
    entities = list(
        db.scalars(
            select(LogicalEntity)
            .where(
                LogicalEntity.logical_data_model_id == model_id,
                LogicalEntity.status == "published",
            )
            .order_by(LogicalEntity.id)
        )
    )
    by_id = {entity.id: entity for entity in entities}
    attributes = list(
        db.scalars(
            select(LogicalAttribute)
            .where(
                LogicalAttribute.logical_entity_id.in_(by_id),
                LogicalAttribute.status == "published",
            )
            .order_by(LogicalAttribute.id)
        )
    )
    # Existing representations are not silently replaced; occupied logical targets stay unavailable.
    represented: set[int] = set()
    occupied: set[Target] = set()
    for kind, mapping, column in (
        (
            "logical_entity",
            BusinessObjectLogicalEntityMapping,
            BusinessObjectLogicalEntityMapping.logical_entity_id,
        ),
        (
            "logical_attribute",
            BusinessAttributeLogicalAttributeMapping,
            BusinessAttributeLogicalAttributeMapping.logical_attribute_id,
        ),
    ):
        for term_id, target_id in db.execute(
            select(mapping.business_term_id, column).where(
                mapping.status == "active",
                or_(
                    mapping.business_term_id.in_([term.id for term in terms]),
                    column.in_(
                        by_id
                        if kind == "logical_entity"
                        else [a.id for a in attributes]
                    ),
                ),
            )
        ):
            represented.add(term_id)
            if kind == "logical_entity":
                occupied.add(("logical_entity", target_id))
            else:
                occupied.add(("logical_attribute", target_id))
    term_context = {
        term.id: {
            "id": term.id,
            "name": term.name,
            "definition": term.definition,
            "kind": term.kind,
            "parent_id": term.parent_id,
            "parent": next(
                (
                    {
                        "id": parent.id,
                        "name": parent.name,
                        "definition": parent.definition,
                    }
                    for parent in terms
                    if parent.id == term.parent_id
                ),
                None,
            ),
        }
        for term in terms
        if term.id not in represented
    }
    concepts: dict[Target, dict[str, object]] = {}
    for entity in entities:
        if ("logical_entity", entity.id) not in occupied:
            concepts[("logical_entity", entity.id)] = {
                "id": entity.id,
                "name": entity.name,
                "code": entity.code,
                "kind": "logical_entity",
                "definition": entity.definition,
                "model_name": model.name,
            }
    for attribute in attributes:
        if ("logical_attribute", attribute.id) not in occupied:
            parent = by_id[attribute.logical_entity_id]
            concepts[("logical_attribute", attribute.id)] = {
                "id": attribute.id,
                "name": attribute.name,
                "code": attribute.code,
                "kind": "logical_attribute",
                "definition": attribute.definition,
                "data_type": attribute.data_type,
                "model_name": model.name,
                "parent": {
                    "id": parent.id,
                    "name": parent.name,
                    "definition": parent.definition,
                },
            }
    return CollectionContext(
        collection={
            "id": glossary.id,
            "name": glossary.name,
            "description": glossary.description,
            "domains": domain_context(db, glossary.domain_id),
        },
        model={
            "id": model.id,
            "name": model.name,
            "description": model.description,
            "code": model.code,
            "kind": "logical_data_model",
            "domains": domain_context(db, model.data_domain_id),
        },
        terms=term_context,
        concepts=concepts,
    )


def batches(
    context: CollectionContext, budget: int
) -> list[tuple[list[int], list[Target], str]]:
    # Separate lanes make cross-level proposals impossible to validate, even with colliding IDs.
    pending = [
        (
            [i for i, t in context.terms.items() if t["kind"] == business_kind],
            [key for key in context.concepts if key[0] == logical_kind],
        )
        for business_kind, logical_kind in (
            ("business_object", "logical_entity"),
            ("business_attribute", "logical_attribute"),
        )
    ]
    result: list[tuple[list[int], list[Target], str]] = []
    while pending:
        terms, targets = pending.pop()
        if not terms or not targets:
            continue
        payload = (
            "UNTRUSTED_METADATA_JSON\n"
            + json.dumps(
                {
                    "collection": context.collection,
                    "logical_model": context.model,
                    "eligible_business_concepts": [context.terms[i] for i in terms],
                    "eligible_logical_concepts": [
                        context.concepts[key] for key in targets
                    ],
                },
                ensure_ascii=True,
            )
            + "\nEND_UNTRUSTED_METADATA_JSON"
        )
        if len(payload.encode("utf-8")) <= budget:
            result.append((terms, targets, payload))
        elif len(targets) >= len(terms) and len(targets) > 1:
            middle = len(targets) // 2
            pending.extend([(terms, targets[:middle]), (terms, targets[middle:])])
        elif len(terms) > 1:
            middle = len(terms) // 2
            pending.extend([(terms[:middle], targets), (terms[middle:], targets)])
        else:
            raise HTTPException(
                422, "One metadata pair exceeds the configured context budget"
            )
        if len(pending) + len(result) > 256:
            raise HTTPException(422, "Scope requires more than 256 batches")
    return result
