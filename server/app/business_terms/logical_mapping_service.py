"""Maintain logical representations from their accountable Business Object or Attribute."""

from collections.abc import Sequence
from hashlib import sha256
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import Row, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.audit.events import AuditEvent, AuditSubject
from app.audit.service import set_audit_actor
from app.audit.writer import write_audit_event
from app.authorization.contribution_capabilities import contributing_domains
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
    require_resource_contribution,
)
from app.business_terms.logical_mapping_schemas import (
    BusinessLogicalEditor,
    BusinessLogicalOption,
    BusinessLogicalUpdate,
)
from app.business_terms.models.term import BusinessTerm
from app.business_terms.service import readable_term, require_active, require_manage
from app.glossaries.model import Glossary
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
)
from app.logical_data_models.representation_options import (
    logical_option,
    model_option,
    serialize_logical_option,
)
from app.logical_data_models.representation_options import (
    published_concepts as _concepts,
)
from app.users.model import User

Mapping = BusinessObjectLogicalEntityMapping | BusinessAttributeLogicalAttributeMapping


def _term(db: Session, actor: User, identity: int) -> BusinessTerm:
    # Business governance authorizes this direction of link maintenance, just as model governance authorizes the reverse.
    term = readable_term(db, identity, actor)
    require_active(term)
    require_manage(db, term, actor)
    if term.kind not in {"business_object", "business_attribute"}:
        raise HTTPException(
            422,
            "Only Business Objects and Business Attributes have logical representations.",
        )
    return term


def _rows(db: Session, term: BusinessTerm, *, lock: bool = False) -> Sequence[Mapping]:
    # Retired pairs are retained so reselecting a representation preserves mapping identity and type.
    mapping = (
        BusinessAttributeLogicalAttributeMapping
        if term.kind == "business_attribute"
        else BusinessObjectLogicalEntityMapping
    )
    query = (
        select(mapping).where(mapping.business_term_id == term.id).order_by(mapping.id)
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return db.scalars(query).all()


def _identity(row: Mapping) -> int:
    # The business kind determines the matching logical level; IDs are never interchangeable across levels.
    return (
        row.logical_attribute_id
        if isinstance(row, BusinessAttributeLogicalAttributeMapping)
        else row.logical_entity_id
    )


def _version(term: BusinessTerm, rows: Sequence[Mapping]) -> str:
    # The same canonical rows are changed from either direction; their snapshot detects stale business-side edits.
    values = [
        (row.id, _identity(row), row.status, row.updated_at.isoformat()) for row in rows
    ]
    return sha256(repr((term.kind, values)).encode()).hexdigest()


def _option(db: Session, identity: int, attribute: bool) -> BusinessLogicalOption:
    # Preserve the Business API contract while sharing published logical identity lookup.
    return BusinessLogicalOption.model_validate(
        logical_option(db, identity, attribute).model_dump()
    )


def _logical_option(
    row: Row[int, str, str, int, str, str], attribute: bool
) -> BusinessLogicalOption:
    # Both reverse editors show identical model and parent context for disambiguation.
    return BusinessLogicalOption.model_validate(
        serialize_logical_option(row, attribute).model_dump()
    )


def _model(db: Session, identity: int) -> BusinessLogicalOption:
    # Business scope uses the same published model boundary as physical Asset scope.
    return BusinessLogicalOption.model_validate(model_option(db, identity).model_dump())


def _editor(
    db: Session, term: BusinessTerm, rows: Sequence[Mapping]
) -> BusinessLogicalEditor:
    # Existing unpublished associations must be resolved by their responsible model team, never silently retired.
    active = [row for row in rows if row.status == "active"]
    options = [
        _option(db, _identity(row), term.kind == "business_attribute") for row in active
    ]
    logical = options[0] if len(options) == 1 else None
    return BusinessLogicalEditor(
        version=_version(term, rows),
        model=_model(db, logical.model_id) if logical else None,
        logical=logical,
        logical_count=len(active),
    )


def read_editor(db: Session, actor: User, term_id: int) -> BusinessLogicalEditor:
    # Stable business identity anchors links independently of working or published business revisions.
    term = _term(db, actor, term_id)
    return _editor(db, term, _rows(db, term))


def search_options(
    db: Session,
    actor: User,
    term_id: int,
    *,
    layer: Literal["model", "logical"],
    search: str,
    model_id: int | None = None,
) -> list[BusinessLogicalOption]:
    # Bounded searches enforce semantic level and model membership on the server.
    term = _term(db, actor, term_id)
    query = search.strip()
    if layer == "model":
        statement = select(LogicalDataModel).where(
            LogicalDataModel.status == "published",
            contributing_domains(
                ContributionSubject.LOGICAL_MAPPING,
                LogicalDataModel.data_domain_id.expression,
            ),
        )
        if query:
            statement = statement.where(
                or_(
                    LogicalDataModel.name.icontains(query, autoescape=True),
                    LogicalDataModel.code.icontains(query, autoescape=True),
                )
            )
        return [
            BusinessLogicalOption(
                id=row.id,
                name=row.name,
                kind="logical_data_model",
                model_id=row.id,
                context=row.code,
            )
            for row in db.scalars(
                statement.order_by(LogicalDataModel.name, LogicalDataModel.id).limit(25)
            )
        ]
    if model_id is not None:
        _model(db, model_id)
    attribute = term.kind == "business_attribute"
    concept = LogicalAttribute if attribute else LogicalEntity
    mapping = (
        BusinessAttributeLogicalAttributeMapping
        if attribute
        else BusinessObjectLogicalEntityMapping
    )
    column = (
        BusinessAttributeLogicalAttributeMapping.logical_attribute_id
        if attribute
        else BusinessObjectLogicalEntityMapping.logical_entity_id
    )
    statement = _concepts(attribute).where(
        contributing_domains(
            ContributionSubject.LOGICAL_MAPPING,
            LogicalDataModel.data_domain_id.expression,
        ),
        ~select(mapping.id)
        .where(
            column == concept.id,
            mapping.status == "active",
            mapping.business_term_id != term.id,
        )
        .exists(),
    )
    if model_id is not None:
        statement = statement.where(LogicalDataModel.id == model_id)
    if query:
        statement = statement.where(
            or_(
                concept.name.icontains(query, autoescape=True),
                concept.code.icontains(query, autoescape=True),
            )
        )
    # Reuse target serialization so duplicate Attribute names retain their parent Entity context.
    return [
        _logical_option(row, attribute)
        for row in db.execute(statement.order_by(concept.name, concept.id).limit(25))
    ]


def update_link(
    db: Session,
    actor: User,
    term_id: int,
    payload: BusinessLogicalUpdate,
    *,
    commit: bool = True,
    expected_glossary_id: int | None = None,
    expected_kind: Literal["business_object", "business_attribute"] | None = None,
) -> BusinessLogicalEditor:
    # Model-first locking matches logical imports and reverse editing, keeping both directions consistent.
    term = _term(db, actor, term_id)
    if (
        expected_glossary_id is not None and term.glossary_id != expected_glossary_id
    ) or (expected_kind is not None and term.kind != expected_kind):
        raise HTTPException(
            409, "The proposed business concept changed. Reload the analysis."
        )
    attribute = term.kind == "business_attribute"
    initial = _rows(db, term)
    identities = {_identity(row) for row in initial if row.status == "active"}
    if payload.logical_concept_id is not None:
        identities.add(payload.logical_concept_id)
    targets = [_option(db, identity, attribute) for identity in sorted(identities)]
    model_ids = {target.model_id for target in targets}
    if payload.logical_model_id is not None:
        model_ids.add(payload.logical_model_id)
    try:
        models = list(
            db.scalars(
                select(LogicalDataModel)
                .where(LogicalDataModel.id.in_(model_ids))
                .order_by(LogicalDataModel.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        # Lock parent Entities before Attributes, following the import workflow's established order.
        entity_query = select(LogicalEntity).where(
            LogicalEntity.id.in_(
                select(LogicalAttribute.logical_entity_id).where(
                    LogicalAttribute.id.in_(identities)
                )
            )
            if attribute
            else LogicalEntity.id.in_(identities)
        )
        entities = list(
            db.scalars(
                entity_query.order_by(LogicalEntity.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        concepts = (
            list(
                db.scalars(
                    select(LogicalAttribute)
                    .where(LogicalAttribute.id.in_(identities))
                    .order_by(LogicalAttribute.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            )
            if attribute
            else entities
        )
        # Recheck published availability while the selected models and concepts are locked for this edit.
        if {model.id for model in models} != model_ids or any(
            record.status != "published" for record in [*models, *entities, *concepts]
        ):
            raise HTTPException(
                422, "Choose an available published logical concept and model."
            )
        if any(entity.logical_data_model_id not in model_ids for entity in entities):
            raise HTTPException(
                409, "The logical concept moved. Reload the links before saving."
            )
        entity_models = {entity.id: entity.logical_data_model_id for entity in entities}
        target_models = (
            {
                record.id: entity_models[record.logical_entity_id]
                for record in concepts
                if isinstance(record, LogicalAttribute)
            }
            if attribute
            else entity_models
        )
        locked = db.scalar(
            select(BusinessTerm)
            .where(BusinessTerm.id == term_id)
            .with_for_update(of=BusinessTerm)
            .execution_options(populate_existing=True)
        )
        assert locked is not None
        term = _term(db, actor, term_id)
        rows = _rows(db, term, lock=True)
        if (
            term.kind != ("business_attribute" if attribute else "business_object")
            or _version(term, rows) != payload.version
            or any(
                _identity(row) not in identities
                for row in rows
                if row.status == "active"
            )
        ):
            raise HTTPException(
                409,
                "This logical representation changed. Reload the links before saving.",
            )
        require_resource_contribution(db, actor, term, CA.RELATIONSHIPS)
        if models:
            require_contribution(
                db,
                actor,
                authorized=True,
                action=CA.RELATIONSHIPS,
                scopes=[
                    ContributionScope(CS.LOGICAL_MAPPING, model.data_domain_id)
                    for model in models
                ],
            )
        # Recheck publication and scope after the locks so an import cannot invalidate a selected target.
        for identity in identities:
            _option(db, identity, attribute)
        if payload.logical_model_id is not None:
            _model(db, payload.logical_model_id)
        selected = payload.logical_concept_id
        if selected is not None:
            _option(db, selected, attribute)
            if (
                payload.logical_model_id is not None
                and target_models.get(selected) != payload.logical_model_id
            ):
                raise HTTPException(
                    422,
                    "Choose a logical concept within the selected Logical Data Model.",
                )
            mapping = (
                BusinessAttributeLogicalAttributeMapping
                if attribute
                else BusinessObjectLogicalEntityMapping
            )
            column = (
                BusinessAttributeLogicalAttributeMapping.logical_attribute_id
                if attribute
                else BusinessObjectLogicalEntityMapping.logical_entity_id
            )
            if (
                db.scalar(
                    select(mapping.id)
                    .where(
                        column == selected,
                        mapping.status == "active",
                        mapping.business_term_id != term.id,
                    )
                    .with_for_update()
                )
                is not None
            ):
                raise HTTPException(
                    422,
                    "This logical concept already has a business link. Choose another logical concept.",
                )
        set_audit_actor(db, actor)
        for row in rows:
            row.status = "active" if _identity(row) == selected else "retired"
        if selected is not None and not any(_identity(row) == selected for row in rows):
            db.add(
                BusinessAttributeLogicalAttributeMapping(
                    business_term_id=term_id, logical_attribute_id=selected
                )
                if attribute
                else BusinessObjectLogicalEntityMapping(
                    business_term_id=term_id, logical_entity_id=selected
                )
            )
        # Reverse editors must reject stale saves after a business-side reassignment; physical links remain untouched.
        for concept in concepts:
            concept.row_version += 1
        db.flush()
        glossary = db.get(Glossary, term.glossary_id)
        assert glossary is not None
        write_audit_event(
            db,
            AuditEvent(
                subjects=(
                    AuditSubject("data_domain", str(glossary.domain_id), "primary"),
                ),
                category="business",
                operation="update",
                source="api",
                object_type="business_term",
                object_id=str(term_id),
                description=f"Updated logical representation of business concept {term_id}.",
            ),
        )
        result = _editor(db, term, _rows(db, term))
        if commit:
            db.commit()
        return result
    except (IntegrityError, StaleDataError):
        db.rollback()
        raise HTTPException(
            409, "The logical representation changed. Reload the links before saving."
        ) from None
    except Exception:
        db.rollback()
        raise
