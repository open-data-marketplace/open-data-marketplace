"""Maintain canonical logical implementations from Table and Column Asset editors."""

from collections.abc import Sequence
from hashlib import sha256
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.assets.access import require_asset_management
from app.assets.model import Asset, AssetType
from app.assets.semantics import FIELD_TYPES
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
)
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.logical_data_models.representation_options import (
    logical_option,
    model_option,
    published_concepts,
    serialize_logical_option,
)
from app.logical_data_models.representation_schemas import (
    LogicalRepresentationEditor,
    LogicalRepresentationOption,
    LogicalRepresentationUpdate,
)
from app.users.model import User

Mapping = LogicalEntityAssetMapping | LogicalAttributeAssetMapping


def _asset(db: Session, actor: User, identity: int) -> tuple[Asset, bool]:
    # Physical-side assertions follow the Asset's existing Source System custody boundary.
    asset = db.get(Asset, identity)
    if asset is None:
        raise HTTPException(404, "Data Asset not found.")
    require_asset_management(db, actor, asset)
    kind = db.scalar(select(AssetType.code).where(AssetType.id == asset.asset_type_id))
    if kind not in ("table", "collection", *FIELD_TYPES):
        raise HTTPException(
            422, "Only dataset and field Assets can have a logical representation."
        )
    return asset, kind in FIELD_TYPES


def _rows(
    db: Session, asset_id: int, attribute: bool, *, lock: bool = False
) -> Sequence[Mapping]:
    # Retired mapping pairs stay available for reactivation with their original type and identity.
    mapping = LogicalAttributeAssetMapping if attribute else LogicalEntityAssetMapping
    statement = select(mapping).where(mapping.asset_id == asset_id).order_by(mapping.id)
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    return db.scalars(statement).all()


def _identity(row: Mapping) -> int:
    # Columns and Tables use distinct logical identity spaces, selected by the persisted Asset subtype.
    return (
        row.logical_attribute_id
        if isinstance(row, LogicalAttributeAssetMapping)
        else row.logical_entity_id
    )


def _version(asset: Asset, attribute: bool, rows: Sequence[Mapping]) -> str:
    # A snapshot of canonical rows detects edits made from the logical side without changing Asset metadata versions.
    return sha256(
        repr(
            (
                asset.asset_type_id,
                attribute,
                [
                    (row.id, _identity(row), row.status, row.updated_at.isoformat())
                    for row in rows
                ],
            )
        ).encode()
    ).hexdigest()


def _editor(
    db: Session, asset: Asset, attribute: bool, rows: Sequence[Mapping]
) -> LogicalRepresentationEditor:
    # Hidden unpublished associations cannot be silently retired by an editor that could not review them.
    options = [
        logical_option(db, _identity(row), attribute)
        for row in rows
        if row.status == "active"
    ]
    logical = options[0] if len(options) == 1 else None
    return LogicalRepresentationEditor(
        version=_version(asset, attribute, rows),
        model=model_option(db, logical.model_id) if logical else None,
        logical=logical,
        logical_count=len(options),
    )


def read_editor(db: Session, actor: User, asset_id: int) -> LogicalRepresentationEditor:
    # Existing imported names, definitions and ownership remain outside the relationship contract.
    asset, attribute = _asset(db, actor, asset_id)
    return _editor(db, asset, attribute, _rows(db, asset_id, attribute))


def search_options(
    db: Session,
    actor: User,
    asset_id: int,
    *,
    layer: Literal["model", "logical"],
    search: str,
    model_id: int | None = None,
) -> list[LogicalRepresentationOption]:
    # Search is authorized through the Asset and bounded to the matching logical level.
    _, attribute = _asset(db, actor, asset_id)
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
            LogicalRepresentationOption(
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
        model_option(db, model_id)
    concept = LogicalAttribute if attribute else LogicalEntity
    mapping = LogicalAttributeAssetMapping if attribute else LogicalEntityAssetMapping
    column = (
        LogicalAttributeAssetMapping.logical_attribute_id
        if attribute
        else LogicalEntityAssetMapping.logical_entity_id
    )
    statement = published_concepts(attribute).where(
        contributing_domains(
            ContributionSubject.LOGICAL_MAPPING,
            LogicalDataModel.data_domain_id.expression,
        ),
        ~select(mapping.id)
        .where(
            column == concept.id,
            mapping.status == "active",
            mapping.asset_id != asset_id,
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
    return [
        serialize_logical_option(row, attribute)
        for row in db.execute(statement.order_by(concept.name, concept.id).limit(25))
    ]


def update_link(
    db: Session, actor: User, asset_id: int, payload: LogicalRepresentationUpdate
) -> LogicalRepresentationEditor:
    # Model-first locking matches imports and logical-side editors; the Asset is locked afterward to serialize reverse saves.
    asset, attribute = _asset(db, actor, asset_id)
    initial = _rows(db, asset_id, attribute)
    identities = {_identity(row) for row in initial if row.status == "active"}
    if payload.logical_concept_id is not None:
        identities.add(payload.logical_concept_id)
    model_ids = {
        logical_option(db, identity, attribute).model_id for identity in identities
    }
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
        # Locking reads recheck publication after concurrent imports, including parent Entities for Column links.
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
            select(Asset)
            .where(Asset.id == asset_id)
            .with_for_update(of=Asset)
            .execution_options(populate_existing=True)
        )
        if locked is None:
            raise HTTPException(404, "Data Asset not found.")
        asset, current_attribute = _asset(db, actor, asset_id)
        rows = _rows(db, asset_id, current_attribute, lock=True)
        if (
            current_attribute != attribute
            or _version(asset, attribute, rows) != payload.version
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
        require_contribution(
            db,
            actor,
            authorized=True,
            action=CA.RELATIONSHIPS,
            scopes=[
                ContributionScope(CS.LOGICAL_MAPPING, asset.resolve_domain_id()),
                *[
                    ContributionScope(CS.LOGICAL_MAPPING, model.data_domain_id)
                    for model in models
                ],
            ],
        )
        selected = payload.logical_concept_id
        if selected is not None:
            logical_option(db, selected, attribute)
            if selected not in target_models:
                raise HTTPException(
                    409, "The logical concept changed. Reload the links before saving."
                )
            if (
                payload.logical_model_id is not None
                and target_models[selected] != payload.logical_model_id
            ):
                raise HTTPException(
                    422,
                    "Choose a logical concept within the selected Logical Data Model.",
                )
            mapping = (
                LogicalAttributeAssetMapping if attribute else LogicalEntityAssetMapping
            )
            column = (
                LogicalAttributeAssetMapping.logical_attribute_id
                if attribute
                else LogicalEntityAssetMapping.logical_entity_id
            )
            if (
                db.scalar(
                    select(mapping.id)
                    .where(
                        column == selected,
                        mapping.status == "active",
                        mapping.asset_id != asset_id,
                    )
                    .with_for_update()
                )
                is not None
            ):
                raise HTTPException(
                    422,
                    "This logical concept already has a physical link. Choose another logical concept.",
                )
        set_audit_actor(db, actor)
        for row in rows:
            row.status = "active" if _identity(row) == selected else "retired"
        if selected is not None and not any(_identity(row) == selected for row in rows):
            db.add(
                LogicalAttributeAssetMapping(
                    asset_id=asset_id, logical_attribute_id=selected
                )
                if attribute
                else LogicalEntityAssetMapping(
                    asset_id=asset_id, logical_entity_id=selected
                )
            )
        # Invalidate stale logical-side editors without changing their imported properties or business links.
        for concept in concepts:
            concept.row_version += 1
        db.flush()
        write_audit_event(
            db,
            AuditEvent(
                subjects=(AuditSubject("data_asset", str(asset_id), "primary"),),
                category="business",
                operation="update",
                source="api",
                object_type="data_asset",
                object_id=str(asset_id),
                description=f"Updated logical representation of Data Asset {asset_id}.",
            ),
        )
        result = _editor(db, asset, attribute, _rows(db, asset_id, attribute))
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
