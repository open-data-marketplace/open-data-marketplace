"""Maintain explicit layer links while preserving imported logical properties."""

from collections.abc import Sequence
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.assets.model import Asset, AssetType
from app.audit.events import AuditEvent, AuditSubject
from app.audit.service import set_audit_actor
from app.audit.writer import write_audit_event
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
)
from app.business_terms.models.term import BusinessTerm
from app.glossaries.ai_mapping.context import scope_assets
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_visibility_clause, visibility_clause
from app.logical_data_models.import_service import can_manage_logical_data_model
from app.logical_data_models.link_schemas import (
    LogicalLinkEditor,
    LogicalLinkOption,
    LogicalLinksUpdate,
)
from app.logical_data_models.link_scope import (
    container_options,
    containment_scope,
    current_scope,
    validate_scope,
)
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.source_systems.model import SourceSystem
from app.users.model import User

BusinessMapping = (
    BusinessObjectLogicalEntityMapping | BusinessAttributeLogicalAttributeMapping
)
PhysicalMapping = LogicalEntityAssetMapping | LogicalAttributeAssetMapping


def _context(
    db: Session,
    actor: User,
    model_id: int,
    identity: int,
    attribute: bool,
    *,
    lock: bool = False,
) -> LogicalEntity | LogicalAttribute:
    # Lock the model before its children, matching import order and serializing link replacements.
    statement = select(LogicalDataModel).where(
        LogicalDataModel.id == model_id, LogicalDataModel.status == "published"
    )
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    model = db.scalar(statement)
    if model is None:
        raise HTTPException(404, "Logical Data Model not found.")
    if not can_manage_logical_data_model(db, actor, model):
        raise HTTPException(403, "You cannot edit links in this Logical Data Model.")
    if lock:
        require_contribution(
            db,
            actor,
            authorized=True,
            action=CA.RELATIONSHIPS,
            scopes=[ContributionScope(CS.LOGICAL_MAPPING, model.data_domain_id)],
        )
    entities = select(LogicalEntity).where(
        LogicalEntity.logical_data_model_id == model_id,
        LogicalEntity.status == "published",
    )
    if attribute:
        entities = entities.where(
            LogicalEntity.id
            == select(LogicalAttribute.logical_entity_id)
            .where(
                LogicalAttribute.id == identity, LogicalAttribute.status == "published"
            )
            .scalar_subquery()
        )
    else:
        entities = entities.where(LogicalEntity.id == identity)
    if lock:
        entities = entities.with_for_update().execution_options(populate_existing=True)
    entity = db.scalar(entities)
    if entity is None:
        raise HTTPException(404, "Logical concept not found in this published model.")
    if not attribute:
        return entity
    attributes = select(LogicalAttribute).where(
        LogicalAttribute.id == identity,
        LogicalAttribute.logical_entity_id == entity.id,
        LogicalAttribute.status == "published",
    )
    if lock:
        attributes = attributes.with_for_update().execution_options(
            populate_existing=True
        )
    record = db.scalar(attributes)
    if record is None:
        raise HTTPException(404, "Logical Attribute not found.")
    return record


def _business_rows(
    db: Session, identity: int, attribute: bool
) -> Sequence[BusinessMapping]:
    # Include retained mapping records so reselecting a retired target preserves its identity and type.
    if attribute:
        return db.scalars(
            select(BusinessAttributeLogicalAttributeMapping).where(
                BusinessAttributeLogicalAttributeMapping.logical_attribute_id
                == identity
            )
        ).all()
    return db.scalars(
        select(BusinessObjectLogicalEntityMapping).where(
            BusinessObjectLogicalEntityMapping.logical_entity_id == identity
        )
    ).all()


def _physical_rows(
    db: Session,
    identity: int,
    attribute: bool,
    *,
    lock: bool = False,
) -> Sequence[PhysicalMapping]:
    # Physical mapping history belongs to the concept rather than to the current form selection.
    statement = (
        select(LogicalAttributeAssetMapping).where(
            LogicalAttributeAssetMapping.logical_attribute_id == identity
        )
        if attribute
        else select(LogicalEntityAssetMapping).where(
            LogicalEntityAssetMapping.logical_entity_id == identity
        )
    )
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    return db.scalars(statement).all()


def _business_options(actor: User, attribute: bool, *, existing: bool = False):
    # Private Collections remain protected in both search and submitted-ID validation.
    statement = (
        select(BusinessTerm.id, BusinessTerm.name, BusinessTerm.kind, Glossary.name)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .where(
            BusinessTerm.kind
            == ("business_attribute" if attribute else "business_object"),
            reference_visibility_clause(actor),
        )
    )
    if not existing:
        statement = statement.where(
            BusinessTerm.referenced_business_concept_id.is_(None)
            | BusinessTerm.archived.is_(False)
        )
    visibility = visibility_clause(actor)
    return statement.where(visibility) if visibility is not None else statement


def _collection_options(actor: User):
    # Collection browsing includes containers with current Business Objects or Attributes.
    statement = select(Glossary).where(
        select(BusinessTerm.id)
        .where(
            BusinessTerm.glossary_id == Glossary.id,
            BusinessTerm.current.is_(True),
            BusinessTerm.archived.is_(False),
            BusinessTerm.kind.in_(("business_object", "business_attribute")),
            reference_visibility_clause(actor),
        )
        .exists()
    )
    visibility = visibility_clause(actor)
    return statement.where(visibility) if visibility is not None else statement


def _collection_option(collection: Glossary) -> LogicalLinkOption:
    # Collection identity disambiguates otherwise identical business names.
    return LogicalLinkOption(
        id=collection.id,
        name=collection.name,
        kind="collection",
        context=None,
        qualified_name=None,
    )


def _validate_collection(db: Session, actor: User, identity: int | None) -> None:
    # Private and missing Collections share a response without revealing catalogue contents.
    if (
        identity is not None
        and db.scalar(_collection_options(actor).where(Glossary.id == identity)) is None
    ):
        raise HTTPException(422, "Choose an available Collection.")


def _physical_options(attribute: bool, *, existing: bool = False):
    # New Entity links accept only Tables; legacy View links remain visible for explicit replacement.
    return (
        select(
            Asset.id,
            Asset.name,
            Asset.display_name,
            AssetType.code,
            SourceSystem.name,
            Asset.external_qualified_name,
        )
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
        .where(
            AssetType.code.in_(
                ("column", "field")
                if attribute
                else ("table", "view", "collection")
                if existing
                else ("table", "collection")
            )
        )
    )


def _business_option(
    db: Session, actor: User, identity: int, attribute: bool, *, existing: bool = False
) -> LogicalLinkOption:
    # Missing, private and wrong-kind IDs share one sanitized validation response.
    row = db.execute(
        _business_options(actor, attribute, existing=existing).where(
            BusinessTerm.id == identity
        )
    ).first()
    if row is None:
        raise HTTPException(
            422,
            "Choose an available Business Attribute."
            if attribute
            else "Choose an available Business Object.",
        )
    return LogicalLinkOption.model_validate(
        dict(id=row[0], name=row[1], kind=row[2], context=row[3], qualified_name=None)
    )


def _physical_option(
    db: Session, identity: int, attribute: bool, *, existing: bool = False
) -> LogicalLinkOption:
    # Revalidate selected Asset subtypes when saving, independently of picker filtering.
    row = db.execute(
        _physical_options(attribute, existing=existing).where(Asset.id == identity)
    ).first()
    if row is None:
        raise HTTPException(
            422,
            "Choose an available Column Asset."
            if attribute
            else "Choose an available Table Asset.",
        )
    return LogicalLinkOption.model_validate(
        dict(
            id=row[0],
            name=row[2] or row[1],
            kind=row[3],
            context=row[4],
            qualified_name=row[5],
        )
    )


def _visible_existing(
    db: Session, actor: User, rows: Sequence[BusinessMapping]
) -> None:
    # Never silently retire a private mapping that the editor was unable to review.
    identities = {row.business_term_id for row in rows if row.status == "active"}
    if not identities:
        return
    query = (
        select(BusinessTerm.id)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .where(
            BusinessTerm.id.in_(identities),
            reference_visibility_clause(actor),
        )
    )
    visibility = visibility_clause(actor)
    if visibility is not None:
        query = query.where(visibility)
    if set(db.scalars(query)) != identities:
        raise HTTPException(
            403,
            "Some existing business links are outside your read access. Their responsible team must update these links.",
        )


def read_editor(
    db: Session, actor: User, model_id: int, identity: int, *, attribute: bool
) -> LogicalLinkEditor:
    # Legacy multiple mappings remain explicit until the author deliberately resolves each selection.
    record = _context(db, actor, model_id, identity, attribute)
    business = _business_rows(db, identity, attribute)
    physical = _physical_rows(db, identity, attribute)
    _visible_existing(db, actor, business)
    active_business = [row for row in business if row.status == "active"]
    active_physical = [row for row in physical if row.status == "active"]
    database, schema = (
        current_scope(db, active_physical[0].asset_id)
        if len(active_physical) == 1
        else (None, None)
    )
    # Restore the exact containing Collection, including legacy containers with retired items.
    collection = (
        db.scalar(
            select(Glossary)
            .join(BusinessTerm, BusinessTerm.glossary_id == Glossary.id)
            .where(BusinessTerm.id == active_business[0].business_term_id)
        )
        if len(active_business) == 1
        else None
    )
    return LogicalLinkEditor(
        collection=_collection_option(collection) if collection is not None else None,
        database=database,
        schema_scope=schema,
        row_version=record.row_version,
        business=_business_option(
            db, actor, active_business[0].business_term_id, attribute, existing=True
        )
        if len(active_business) == 1
        else None,
        physical=_physical_option(
            db, active_physical[0].asset_id, attribute, existing=True
        )
        if len(active_physical) == 1
        else None,
        business_count=len(active_business),
        physical_count=len(active_physical),
    )


def search_options(
    db: Session,
    actor: User,
    model_id: int,
    identity: int,
    *,
    attribute: bool,
    layer: Literal["business", "physical", "database", "schema", "collection"],
    search: str,
    collection_id: int | None = None,
    database_id: int | None = None,
    schema_id: int | None = None,
) -> list[LogicalLinkOption]:
    # Search is bounded and authorized for the selected concept, not a separate catalogue backdoor.
    _context(db, actor, model_id, identity, attribute)
    _visible_existing(db, actor, _business_rows(db, identity, attribute))
    if layer == "collection":
        statement = _collection_options(actor)
        if search.strip():
            statement = statement.where(
                Glossary.name.icontains(search.strip(), autoescape=True)
            )
        return [
            _collection_option(row)
            for row in db.scalars(
                statement.order_by(Glossary.name, Glossary.id).limit(25)
            )
        ]
    if layer == "business":
        _validate_collection(db, actor, collection_id)
        statement = _business_options(actor, attribute)
        if collection_id is not None:
            statement = statement.where(BusinessTerm.glossary_id == collection_id)
        if search.strip():
            statement = statement.where(
                BusinessTerm.name.icontains(search.strip(), autoescape=True)
            )
        return [
            LogicalLinkOption.model_validate(
                dict(
                    id=row[0],
                    name=row[1],
                    kind=row[2],
                    context=row[3],
                    qualified_name=None,
                )
            )
            for row in db.execute(
                statement.order_by(BusinessTerm.name, BusinessTerm.id).limit(25)
            )
        ]
    scope = validate_scope(db, database_id, schema_id) if layer != "database" else None
    statement = (
        container_options(layer)
        if layer in {"database", "schema"}
        else _physical_options(attribute)
    )
    if scope is not None:
        paths = containment_scope(scope)
        statement = statement.where(Asset.id.in_(select(paths.c.asset_id)))
    if search.strip():
        statement = statement.where(
            or_(
                Asset.name.icontains(search.strip(), autoescape=True),
                Asset.display_name.icontains(search.strip(), autoescape=True),
                Asset.external_qualified_name.icontains(
                    search.strip(), autoescape=True
                ),
            )
        )
    return [
        LogicalLinkOption.model_validate(
            dict(
                id=row[0],
                name=row[2] or row[1],
                kind=row[3],
                context=row[4],
                qualified_name=row[5],
            )
        )
        for row in db.execute(statement.order_by(Asset.name, Asset.id).limit(25))
    ]


def update_links(
    db: Session,
    actor: User,
    model_id: int,
    identity: int,
    payload: LogicalLinksUpdate,
    *,
    attribute: bool,
) -> LogicalLinkEditor:
    # Imported properties never enter this contract; both selections succeed or roll back together.
    set_audit_actor(db, actor)
    try:
        record = _context(db, actor, model_id, identity, attribute, lock=True)
        if record.row_version != payload.row_version:
            raise HTTPException(
                409, "This logical concept changed. Reload the editor before saving."
            )
        business = _business_rows(db, identity, attribute)
        physical = _physical_rows(db, identity, attribute)
        _visible_existing(db, actor, business)
        _validate_collection(db, actor, payload.collection_id)
        if payload.business_term_id is not None:
            _business_option(db, actor, payload.business_term_id, attribute)
            if (
                payload.collection_id is not None
                and db.scalar(
                    select(BusinessTerm.glossary_id).where(
                        BusinessTerm.id == payload.business_term_id
                    )
                )
                != payload.collection_id
            ):
                raise HTTPException(
                    422, "Choose a business link within the selected Collection."
                )
        scope = validate_scope(db, payload.database_id, payload.schema_id)
        if payload.asset_id is not None:
            _physical_option(db, payload.asset_id, attribute)
            if scope is not None:
                paths = containment_scope(scope)
                if (
                    db.scalar(
                        select(paths.c.asset_id).where(
                            paths.c.asset_id == payload.asset_id
                        )
                    )
                    is None
                ):
                    raise HTTPException(
                        422,
                        "The selected physical Asset is outside the Database/Schema scope.",
                    )
        # Preserve unchanged mapping types and retire replaced links without deleting their history.
        for row in business:
            row.status = (
                "active"
                if row.business_term_id == payload.business_term_id
                else "retired"
            )
        for row in physical:
            row.status = "active" if row.asset_id == payload.asset_id else "retired"
        if payload.business_term_id is not None and not any(
            row.business_term_id == payload.business_term_id for row in business
        ):
            db.add(
                BusinessAttributeLogicalAttributeMapping(
                    logical_attribute_id=identity,
                    business_term_id=payload.business_term_id,
                )
                if attribute
                else BusinessObjectLogicalEntityMapping(
                    logical_entity_id=identity,
                    business_term_id=payload.business_term_id,
                )
            )
        if payload.asset_id is not None and not any(
            row.asset_id == payload.asset_id for row in physical
        ):
            db.add(
                LogicalAttributeAssetMapping(
                    logical_attribute_id=identity, asset_id=payload.asset_id
                )
                if attribute
                else LogicalEntityAssetMapping(
                    logical_entity_id=identity, asset_id=payload.asset_id
                )
            )
        record.row_version += 1
        db.flush()
        # Catalogue accountability follows the model; legacy unassigned models retain the acting administrator.
        model = db.get(LogicalDataModel, model_id)
        assert model is not None
        subject = (
            AuditSubject("data_domain", str(model.data_domain_id), "primary")
            if model.data_domain_id
            else AuditSubject(
                "application_domain", str(model.application_domain_id), "primary"
            )
            if model.application_domain_id
            else AuditSubject("user", str(actor.id), "primary")
        )
        write_audit_event(
            db,
            AuditEvent(
                subjects=(subject,),
                category="business",
                operation="update",
                source="api",
                object_type="logical_attribute" if attribute else "logical_entity",
                object_id=str(identity),
                description=f"Updated layer links on logical concept {identity} in model {model_id}.",
            ),
        )
        result = read_editor(db, actor, model_id, identity, attribute=attribute)
        db.commit()
        return result
    except (IntegrityError, StaleDataError) as exc:
        db.rollback()
        raise HTTPException(
            409, "The concept or its links changed. Reload before saving."
        ) from exc
    except Exception:
        db.rollback()
        raise


def approve_physical_mapping(
    db: Session,
    actor: User,
    model_id: int,
    identity: int,
    asset_id: int,
    scope_id: int,
    *,
    attribute: bool,
) -> None:
    """Add an implementation in the caller's review transaction, never editing business links."""
    record = _context(db, actor, model_id, identity, attribute, lock=True)
    # Current locking reads protect semantic level and explicit containment from concurrent scans.
    selected, nodes = scope_assets(db, scope_id, lock=True)
    asset = nodes.get(asset_id)
    if (
        not selected.asset_type.is_active
        or asset is None
        or asset.status == "archived"
        or not asset.asset_type.is_active
        or asset.asset_type.code != ("column" if attribute else "table")
    ):
        raise HTTPException(409, "The proposed physical mapping is no longer eligible")
    rows = _physical_rows(db, identity, attribute, lock=True)
    active = [row for row in rows if row.status == "active"]
    if any(row.asset_id != asset_id for row in active):
        raise HTTPException(
            409, "This logical concept already has a physical implementation"
        )
    if active:
        return
    retained = next((row for row in rows if row.asset_id == asset_id), None)
    if retained is not None:
        retained.status = "active"
    else:
        db.add(
            LogicalAttributeAssetMapping(
                logical_attribute_id=identity, asset_id=asset_id
            )
            if attribute
            else LogicalEntityAssetMapping(
                logical_entity_id=identity, asset_id=asset_id
            )
        )
    record.row_version += 1
    set_audit_actor(db, actor)
    try:
        db.flush()
    except (IntegrityError, StaleDataError):
        raise HTTPException(
            409, "The physical implementation changed. Reload the analysis."
        ) from None
    model = db.get(LogicalDataModel, model_id)
    assert model is not None
    subject = (
        AuditSubject("data_domain", str(model.data_domain_id), "primary")
        if model.data_domain_id
        else AuditSubject(
            "application_domain", str(model.application_domain_id), "primary"
        )
        if model.application_domain_id
        else AuditSubject("user", str(actor.id), "primary")
    )
    write_audit_event(
        db,
        AuditEvent(
            subjects=(subject,),
            category="business",
            operation="update",
            source="api",
            object_type="logical_attribute" if attribute else "logical_entity",
            object_id=str(identity),
            description=f"Approved physical implementation of logical concept {identity} in model {model_id}.",
        ),
    )
