"""Review and publish Logical Data Model imports in a single audited transaction."""

import hashlib
import hmac
import json
import time
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import inspect, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.audit.events import AuditEvent, AuditSubject
from app.audit.service import set_audit_actor
from app.audit.writer import write_audit_event
from app.authorization import policy
from app.authorization.contribution_capabilities import (
    availability,
)
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    contribution_decision,
    require_contribution,
)
from app.core.config import encryption_key
from app.core.database.base import Base
from app.domains.model import Domain
from app.logical_data_models.dbml_import_parser import Document, parse_dbml
from app.logical_data_models.import_schemas import (
    LogicalImportChange,
    LogicalImportDomain,
    LogicalImportModel,
    LogicalImportOptions,
    LogicalImportPreview,
    LogicalImportRequest,
    LogicalImportResult,
)
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalDataType,
    LogicalEntity,
    LogicalRelationship,
    LogicalRelationshipAttributePair,
)
from app.users.model import User


@dataclass
class State:
    model: LogicalDataModel | None
    entities: list[LogicalEntity]
    attributes: list[LogicalAttribute]
    relationships: list[LogicalRelationship]
    pairs: list[LogicalRelationshipAttributePair]
    types: list[LogicalDataType]


def _application_domain_ids(db: Session, actor: User) -> set[int]:
    # Model assignments use exact Application Domain ownership or custody, never an Engineer role.
    if actor.is_disabled:
        return set()
    custody = (
        select(UserApplicationDomainResponsibility.id)
        .where(
            UserApplicationDomainResponsibility.application_domain_id
            == ApplicationDomain.id,
            UserApplicationDomainResponsibility.user_id == actor.id,
            UserApplicationDomainResponsibility.role == "data_custodian",
        )
        .exists()
    )
    query = select(ApplicationDomain.id)
    if not policy.is_admin(actor):
        query = query.where(
            or_(ApplicationDomain.application_domain_owner_id == actor.id, custody)
        )
    return set(db.scalars(query))


def can_manage_logical_data_model(
    db: Session,
    actor: User,
    model: LogicalDataModel,
    app_ids: set[int] | None = None,
) -> bool:
    # Either responsible team may maintain contents; changing links has separate field authority.
    return not actor.is_disabled and (
        policy.is_admin(actor)
        or (
            model.data_domain_id is not None
            and policy.can_manage_catalog_domain(db, actor, model.data_domain_id)
        )
        or (
            model.application_domain_id is not None
            and model.application_domain_id
            in (app_ids if app_ids is not None else _application_domain_ids(db, actor))
        )
    )


def can_delete_logical_data_model(
    db: Session, actor: User, model: LogicalDataModel, app_ids: set[int] | None = None
) -> bool:
    # UI availability supplements the same authority used by the destructive service.
    return (
        can_authorize_model_deletion(db, actor, model, app_ids)
        and availability(
            db, actor, ContributionSubject.LOGICAL_DATA_MODEL, model.data_domain_id
        ).allowed
    )


def can_authorize_model_deletion(
    db: Session,
    actor: User,
    model: LogicalDataModel,
    app_ids: set[int] | None = None,
) -> bool:
    """Deleting the container removes every assignment, so each responsible team must authorize it."""
    if actor.is_disabled:
        return False
    if policy.is_admin(actor):
        return True
    if model.data_domain_id is None and model.application_domain_id is None:
        return False
    if model.data_domain_id is not None and not policy.can_manage_catalog_domain(
        db, actor, model.data_domain_id
    ):
        return False
    return model.application_domain_id is None or model.application_domain_id in (
        app_ids if app_ids is not None else _application_domain_ids(db, actor)
    )


def options(db: Session, actor: User) -> LogicalImportOptions:
    # Only the person's assigned domains are selectable; existing out-of-scope links stay visible.
    all_domains = {
        d.id: d for d in db.scalars(select(Domain).order_by(Domain.name, Domain.id))
    }
    domains = [
        d
        for d in all_domains.values()
        if not actor.is_disabled
        and policy.can_manage_catalog_domain(db, actor, d.id)
        and availability(
            db, actor, ContributionSubject.LOGICAL_DATA_MODEL, d.id
        ).allowed
    ]
    ids = {d.id for d in domains}
    all_apps = {
        d.id: d
        for d in db.scalars(
            select(ApplicationDomain).order_by(
                ApplicationDomain.name, ApplicationDomain.id
            )
        )
    }
    app_ids = _application_domain_ids(db, actor)
    models = db.scalars(
        select(LogicalDataModel)
        .where(LogicalDataModel.status == "published")
        .order_by(LogicalDataModel.name, LogicalDataModel.id)
    )
    return LogicalImportOptions(
        can_import=bool(domains or app_ids),
        domains=[LogicalImportDomain(id=d.id, name=d.name) for d in domains],
        application_domains=[
            LogicalImportDomain(id=d.id, name=d.name)
            for d in all_apps.values()
            if d.id in app_ids
        ],
        models=[
            LogicalImportModel(
                id=m.id,
                name=m.name,
                description=m.description,
                data_domain_id=m.data_domain_id,
                application_domain_id=m.application_domain_id,
                data_domain_name=all_domains[m.data_domain_id].name
                if m.data_domain_id in all_domains
                else None,
                application_domain_name=all_apps[m.application_domain_id].name
                if m.application_domain_id in all_apps
                else None,
                can_set_data_domain=bool(ids)
                and (m.data_domain_id is None or m.data_domain_id in ids),
                can_set_application_domain=bool(app_ids)
                and (
                    m.application_domain_id is None
                    or m.application_domain_id in app_ids
                ),
                can_delete=can_delete_logical_data_model(db, actor, m, app_ids),
            )
            for m in models
            if can_manage_logical_data_model(db, actor, m, app_ids)
            and availability(
                db, actor, ContributionSubject.LOGICAL_DATA_MODEL, m.data_domain_id
            ).allowed
        ],
    )


def _state(db: Session, actor: User, request: LogicalImportRequest) -> State:
    # Recheck both domain links and live authority on every preview and confirmation.
    if actor.is_disabled:
        raise HTTPException(403, "You cannot import Logical Data Models.")
    app_ids = _application_domain_ids(db, actor)
    model = None
    if request.model_id is not None:
        model = db.scalar(
            select(LogicalDataModel)
            .where(
                LogicalDataModel.id == request.model_id,
                LogicalDataModel.status == "published",
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if model is None:
            raise HTTPException(404, "Logical Data Model not found.")
        if not can_manage_logical_data_model(db, actor, model, app_ids):
            raise HTTPException(403, "You cannot update this Logical Data Model.")
    # An unchanged link may be retained by the other team, but removal/reassignment requires its authority.
    for selected, current, domain_type, label in (
        (
            request.data_domain_id,
            model.data_domain_id if model else None,
            Domain,
            "Data Domain",
        ),
        (
            request.application_domain_id,
            model.application_domain_id if model else None,
            ApplicationDomain,
            "Application Domain",
        ),
    ):
        if (
            selected is not None
            and db.scalar(
                select(domain_type.id)
                .where(domain_type.id == selected)
                .with_for_update()
            )
            is None
        ):
            raise HTTPException(404, f"{label} not found.")
        if selected == current:
            continue
        for domain_id in {current, selected}:
            if domain_id is None:
                continue
            allowed = (
                policy.can_manage_catalog_domain(db, actor, domain_id)
                if domain_type is Domain
                else domain_id in app_ids
            )
            if not allowed:
                raise HTTPException(403, f"You cannot change this {label} assignment.")
    if model is None:
        return State(None, [], [], [], [], [])
    return model_state(db, model)


def model_state(db: Session, model: LogicalDataModel) -> State:
    """Lock model-owned contents consistently for imports and deletion."""
    entities = list(
        db.scalars(
            select(LogicalEntity)
            .where(LogicalEntity.logical_data_model_id == model.id)
            .order_by(LogicalEntity.id)
            .with_for_update()
        )
    )
    attributes = list(
        db.scalars(
            select(LogicalAttribute)
            .join(LogicalEntity)
            .where(LogicalEntity.logical_data_model_id == model.id)
            .order_by(LogicalAttribute.id)
            .with_for_update()
        )
    )
    relationships = list(
        db.scalars(
            select(LogicalRelationship)
            .where(LogicalRelationship.logical_data_model_id == model.id)
            .order_by(LogicalRelationship.id)
            .with_for_update()
        )
    )
    pairs = list(
        db.scalars(
            select(LogicalRelationshipAttributePair)
            .join(
                LogicalRelationship,
                LogicalRelationship.id
                == LogicalRelationshipAttributePair.relationship_id,
            )
            .where(LogicalRelationship.logical_data_model_id == model.id)
            .order_by(LogicalRelationshipAttributePair.id)
            .with_for_update()
        )
    )
    types = list(
        db.scalars(
            select(LogicalDataType)
            .where(LogicalDataType.logical_data_model_id == model.id)
            .order_by(LogicalDataType.id)
            .with_for_update()
        )
    )
    if len(entities) + len(attributes) + len(relationships) + len(types) > 15000:
        raise HTTPException(413, "This model exceeds the interactive import limit.")
    return State(model, entities, attributes, relationships, pairs, types)


def _values(row: Base) -> dict[str, object]:
    # Snapshot every stored value, including annotations not edited by the importer.
    return {c.key: getattr(row, c.key) for c in inspect(type(row)).columns}


def _token(
    actor: User, request: LogicalImportRequest, state: State, expiry: int
) -> str:
    # Signed previews bind the actor, exact file/options, target snapshot and a short validity period.
    payload = {
        "actor": actor.id,
        "expires": expiry,
        "request": request.model_dump(exclude={"preview_token", "confirm_removals"}),
        "state": [
            [_values(row) for row in rows]
            for rows in (
                [state.model] if state.model else [],
                state.entities,
                state.attributes,
                state.relationships,
                state.pairs,
                state.types,
            )
        ],
    }
    signature = hmac.new(
        encryption_key().get_secret_value().encode(),
        json.dumps(payload, sort_keys=True, default=str).encode(),
        hashlib.sha256,
    ).hexdigest()
    return f"{expiry}.{signature}"


def _changes(
    document: Document, state: State, request: LogicalImportRequest
) -> tuple[list[LogicalImportChange], dict[str, set[int]]]:
    # Codes are model-scoped Entity/Attribute identities; named Refs match by their exact names.
    names = {e.id: e.code for e in state.entities}
    incoming: dict[str, set[str]] = {
        "entity": set(document.entities),
        "attribute": {
            json.dumps([e.name, a.name])
            for e in document.entities.values()
            for a in e.columns
        },
        "relationship": {r.name for r in document.references},
        "data_type": set(document.enums),
    }
    existing: dict[str, dict[str, int]] = {
        "entity": {e.code: e.id for e in state.entities},
        "attribute": {
            json.dumps([names[a.logical_entity_id], a.code]): a.id
            for a in state.attributes
        },
        "relationship": {r.name: r.id for r in state.relationships},
        "data_type": {t.code: t.id for t in state.types},
    }
    changes: list[LogicalImportChange] = []
    removed: dict[str, set[int]] = {key: set() for key in incoming}
    for kind in incoming:
        for name, row_id in sorted(existing[kind].items()):
            remove = request.mode == "replace" or (
                request.mode == "synchronize" and name not in incoming[kind]
            )
            if remove:
                removed[kind].add(row_id)
                changes.append(
                    LogicalImportChange.model_validate(
                        {
                            "object_type": kind,
                            "name": ".".join(json.loads(name))
                            if kind == "attribute"
                            else name,
                            "action": "remove",
                        }
                    )
                )
            elif name not in incoming[kind]:
                changes.append(
                    LogicalImportChange.model_validate(
                        {
                            "object_type": kind,
                            "name": ".".join(json.loads(name))
                            if kind == "attribute"
                            else name,
                            "action": "retain",
                        }
                    )
                )
        for name in sorted(incoming[kind]):
            action = (
                "update"
                if name in existing[kind] and request.mode != "replace"
                else "add"
            )
            changes.append(
                LogicalImportChange.model_validate(
                    {
                        "object_type": kind,
                        "name": ".".join(json.loads(name))
                        if kind == "attribute"
                        else name,
                        "action": action,
                    }
                )
            )
    return changes, removed


def _blockers(
    db: Session, state: State, document: Document, removed: dict[str, set[int]]
) -> list[str]:
    # Refuse deletion of governed mappings or references; imports never cascade into another concept.
    targets = {
        "logical_entity": removed["entity"],
        "logical_attribute": removed["attribute"],
        "logical_data_type": removed["data_type"],
    }
    # Uploaded relationships and attributes will release their old references before removals.
    updated_relationships = {
        r.id
        for r in state.relationships
        if r.name in {ref.name for ref in document.references}
    }
    entity_codes = {e.id: e.code for e in state.entities}
    uploaded_attributes = {
        (entity.name, column.name)
        for entity in document.entities.values()
        for column in entity.columns
    }
    updated_attributes = {
        a.id
        for a in state.attributes
        if (entity_codes[a.logical_entity_id], a.code) in uploaded_attributes
    }
    errors: list[str] = []
    for table in Base.metadata.tables.values():
        for fk in table.foreign_keys:
            ids = targets.get(fk.column.table.name, set())
            if not ids:
                continue
            condition = fk.parent.in_(ids)
            if table.name == "logical_attribute":
                exempt = removed["attribute"] | (
                    updated_attributes
                    if fk.column.table.name == "logical_data_type"
                    else set()
                )
                condition &= table.c.id.not_in(exempt)
            elif table.name == "logical_relationship":
                condition &= table.c.id.not_in(
                    removed["relationship"] | updated_relationships
                )
            elif table.name == "logical_relationship_attribute_pair":
                condition &= table.c.relationship_id.not_in(
                    removed["relationship"] | updated_relationships
                )
            found = db.scalar(
                select(table.c.id).where(condition).limit(1).with_for_update()
            )
            if found is not None:
                errors.append(
                    "Some objects selected for removal are still referenced by mappings, Business Rules, retained relationships or other models. Remove those references or use Merge."
                )
    if state.model and any(
        r.source_entity_id not in {e.id for e in state.entities}
        for r in state.relationships
    ):
        errors.append(
            "This model has inconsistent relationship ownership and cannot be imported."
        )
    return list(dict.fromkeys(errors))


def _prepare(
    db: Session, actor: User, request: LogicalImportRequest
) -> tuple[Document, State, LogicalImportPreview, dict[str, set[int]]]:
    # Preview and confirmation run the same parser, authority checks and removal analysis.
    state = _state(db, actor, request)
    document = parse_dbml(request.content)
    changes, removed = _changes(document, state, request)
    errors = _blockers(db, state, document, removed)
    warnings = [
        *document.warnings,
        "Entity and Attribute codes match exact DBML names; renames are treated as new objects.",
        "Matched objects are updated from the file; other business annotations and mappings are preserved.",
        "The imported model and its imported contents will be published immediately.",
    ]
    if request.mode == "replace":
        warnings.append(
            "Replace resets logical object identities. Existing mapped objects cannot be removed."
        )
    preview = LogicalImportPreview(
        changes=changes,
        errors=errors,
        warnings=warnings,
        added=sum(c.action == "add" for c in changes),
        updated=sum(c.action == "update" for c in changes),
        removed=sum(c.action == "remove" for c in changes),
        retained=sum(c.action == "retain" for c in changes),
    )
    return document, state, preview, removed


def preview_import(
    db: Session, actor: User, request: LogicalImportRequest
) -> LogicalImportPreview:
    # Preview holds no writes or database locks after returning its signed plan.
    try:
        _, state, preview, _ = _prepare(db, actor, request)
        scopes = [ContributionScope(CS.LOGICAL_DATA_MODEL, request.data_domain_id)]
        if state.model is not None:
            scopes.append(
                ContributionScope(CS.LOGICAL_DATA_MODEL, state.model.data_domain_id)
            )
        decision = contribution_decision(
            db, actor, authorized=True, action=CA.IMPORT, scopes=scopes
        )
        if decision.denial is not None:
            # Parsing remains available, but a restricted destination cannot produce a ready-to-import token.
            preview.errors.append(decision.denial.message)
        if not preview.errors:
            preview.preview_token = _token(
                actor, request, state, int(time.time()) + 1800
            )
        return preview
    finally:
        db.rollback()


def delete_contents(db: Session, state: State, removed: dict[str, set[int]]):
    # Only unreferenced records are removed; earlier import steps release internal dependencies.
    for rows, kind in (
        (state.relationships, "relationship"),
        (state.attributes, "attribute"),
        (state.entities, "entity"),
        (state.types, "data_type"),
    ):
        for row in rows:
            if row.id in removed[kind]:
                db.delete(row)
        db.flush()


def _apply(
    db: Session,
    document: Document,
    state: State,
    request: LogicalImportRequest,
    removed: dict[str, set[int]],
) -> LogicalDataModel:
    # Retain the container identity for all update modes and only reset contents for Replace.
    model = state.model or LogicalDataModel(
        code="DBML_"
        + hashlib.sha256((request.preview_token or "").encode()).hexdigest()[:32],
        name=request.name,
        status="published",
    )
    model.name, model.description, model.data_domain_id = (
        request.name,
        request.description or None,
        request.data_domain_id,
    )
    model.application_domain_id = request.application_domain_id
    if state.model:
        model.row_version += 1
    db.add(model)
    db.flush()
    # Release old internal pairs first, while preserving external references and mapped identities.
    updated_relationships = {
        r.id
        for r in state.relationships
        if r.name in {ref.name for ref in document.references}
    }
    for pair in state.pairs:
        if pair.relationship_id in removed["relationship"] | updated_relationships:
            db.delete(pair)
    db.flush()
    initial_removals = {
        kind: ids if kind == "relationship" or request.mode == "replace" else set()
        for kind, ids in removed.items()
    }
    delete_contents(db, state, initial_removals)
    types = {t.code: t for t in state.types if t.id not in removed["data_type"]}
    for name, values in document.enums.items():
        datatype = types.get(name) or LogicalDataType(
            logical_data_model_id=model.id, name=name, code=name, status="published"
        )
        datatype.allowed_values, datatype.status = values, "published"
        db.add(datatype)
        types[name] = datatype
    db.flush()
    entities = {e.code: e for e in state.entities if e.id not in removed["entity"]}
    attrs = {
        (a.logical_entity_id, a.code): a
        for a in state.attributes
        if a.id not in removed["attribute"]
    }
    for ordinal, entity in enumerate(document.entities.values()):
        row = entities.get(entity.name) or LogicalEntity(
            logical_data_model_id=model.id, name=entity.name, code=entity.name
        )
        row.definition, row.ordinal, row.status = (
            entity.definition,
            ordinal,
            "published",
        )
        db.add(row)
        db.flush()
        entities[entity.name] = row
        for order, column in enumerate(entity.columns):
            attr = attrs.get((row.id, column.name)) or LogicalAttribute(
                logical_entity_id=row.id, name=column.name, code=column.name
            )
            attr.definition, attr.ordinal, attr.data_type = (
                column.definition,
                order,
                column.data_type,
            )
            attr.length = attr.precision = attr.scale = None
            attr.logical_data_type_id = (
                types[column.data_type].id if column.data_type in types else None
            )
            (
                attr.is_primary_identifier,
                attr.is_foreign_identifier,
                attr.is_mandatory,
            ) = column.primary, column.foreign, column.mandatory
            attr.status = "published"
            db.add(attr)
            attrs[(row.id, column.name)] = attr
    db.flush()
    relationships = {
        r.name: r for r in state.relationships if r.id not in removed["relationship"]
    }
    for ref in document.references:
        source, target = entities[ref.source], entities[ref.target]
        row = relationships.get(ref.name) or LogicalRelationship(
            logical_data_model_id=model.id,
            source_entity_id=source.id,
            target_entity_id=target.id,
            name=ref.name,
        )
        # Replacement endpoint pairs preserve the Relationship identity and annotations.
        row.source_entity_id, row.target_entity_id, row.status = (
            source.id,
            target.id,
            "published",
        )
        source_mandatory = all(
            attrs[(source.id, name)].is_mandatory for name in ref.source_columns
        )
        target_mandatory = all(
            attrs[(target.id, name)].is_mandatory for name in ref.target_columns
        )
        row.source_cardinality = (
            "ZERO_OR_MANY"
            if ref.operator in (">", "<>")
            else "EXACTLY_ONE"
            if target_mandatory
            else "ZERO_OR_ONE"
        )
        row.target_cardinality = (
            "ZERO_OR_MANY"
            if ref.operator in ("<", "<>")
            else "EXACTLY_ONE"
            if source_mandatory
            else "ZERO_OR_ONE"
        )
        db.add(row)
        db.flush()
        for ordinal, (left, right) in enumerate(
            zip(ref.source_columns, ref.target_columns, strict=True)
        ):
            db.add(
                LogicalRelationshipAttributePair(
                    relationship_id=row.id,
                    source_entity_id=source.id,
                    target_entity_id=target.id,
                    source_attribute_id=attrs[(source.id, left)].id,
                    target_attribute_id=attrs[(target.id, right)].id,
                    ordinal=ordinal,
                )
            )
    db.flush()
    if request.mode == "synchronize":
        # Rewired relationships and Attribute types no longer point at objects absent from the file.
        delete_contents(
            db,
            state,
            {
                kind: ids if kind != "relationship" else set()
                for kind, ids in removed.items()
            },
        )
    return model


def commit_import(
    db: Session, actor: User, request: LogicalImportRequest
) -> LogicalImportResult:
    # Any failed parse, stale review, dependency check or database write rolls back the entire import.
    set_audit_actor(db, actor)
    try:
        document, state, preview, removed = _prepare(db, actor, request)
        try:
            expiry = int((request.preview_token or "").split(".")[0])
        except ValueError:
            expiry = 0
        expected = _token(actor, request, state, expiry)
        if expiry < time.time() or not hmac.compare_digest(
            request.preview_token or "", expected
        ):
            raise HTTPException(
                409,
                "The file, options or model changed, or the review expired. Review changes again.",
            )
        if preview.errors:
            raise HTTPException(409, preview.errors[0])
        if preview.removed and not request.confirm_removals:
            raise HTTPException(
                422, "Confirm removal of the objects shown in the preview."
            )
        scopes = [ContributionScope(CS.LOGICAL_DATA_MODEL, request.data_domain_id)]
        if state.model is not None:
            scopes.append(
                ContributionScope(CS.LOGICAL_DATA_MODEL, state.model.data_domain_id)
            )
        require_contribution(
            db, actor, authorized=True, action=CA.IMPORT, scopes=scopes
        )
        model = _apply(db, document, state, request, removed)
        # The import receipt records safe IDs and counts, never file contents or definitions.
        write_audit_event(
            db,
            AuditEvent(
                category="business",
                operation="import",
                source="import",
                object_type="logical_data_model",
                object_id=str(model.id),
                subjects=(
                    (
                        AuditSubject(
                            "data_domain", str(request.data_domain_id), "primary"
                        ),
                    )
                    if request.data_domain_id is not None
                    else ()
                )
                + (
                    (
                        AuditSubject(
                            "application_domain",
                            str(request.application_domain_id),
                            "related"
                            if request.data_domain_id is not None
                            else "primary",
                        ),
                    )
                    if request.application_domain_id is not None
                    else ()
                ),
                description=f"Logical Data Model {model.id} imported; mode={request.mode}; added={preview.added}, updated={preview.updated}, removed={preview.removed}, retained={preview.retained}.",
            ),
        )
        result = LogicalImportResult(model_id=model.id, name=model.name)
        db.commit()
        return result
    except (IntegrityError, StaleDataError) as exc:
        db.rollback()
        raise HTTPException(
            409, "The model or its references changed. Review changes again."
        ) from exc
    except Exception:
        db.rollback()
        raise
