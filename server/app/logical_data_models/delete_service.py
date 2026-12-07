"""Delete an authorized model without cascading into other governed catalogue records."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.audit.events import AuditEvent, AuditSubject
from app.audit.service import set_audit_actor
from app.audit.writer import write_audit_event
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contributions import require_resource_contribution
from app.core.database.errors import RETRYABLE_TRANSACTION_STATES, sqlstate
from app.logical_data_models import import_service
from app.logical_data_models.model import LogicalDataModel
from app.users.model import User


def delete_model(db: Session, actor: User, model_id: int) -> None:
    """Remove model-owned structure atomically; restrictive references protect shared history."""
    if actor.is_disabled:
        raise HTTPException(403, "You cannot delete Logical Data Models.")
    try:
        model = db.scalar(
            select(LogicalDataModel)
            .where(LogicalDataModel.id == model_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if model is None:
            raise HTTPException(404, "Logical Data Model not found.")
        if not import_service.can_authorize_model_deletion(db, actor, model):
            raise HTTPException(
                403,
                "You cannot delete this Logical Data Model. Authority over every assigned domain is required.",
            )
        require_resource_contribution(db, actor, model, CA.DELETE)
        state = import_service.model_state(db, model)
        entity_ids = {row.id for row in state.entities}
        if any(row.source_entity_id not in entity_ids for row in state.relationships):
            raise HTTPException(
                409,
                "This model has inconsistent relationship ownership and cannot be deleted.",
            )
        set_audit_actor(db, actor)
        # Release only owned relationships; incoming references, mappings and Rule history must remain.
        for pair in state.pairs:
            db.delete(pair)
        db.flush()
        import_service.delete_contents(
            db,
            state,
            {
                "relationship": {row.id for row in state.relationships},
                "attribute": {row.id for row in state.attributes},
                "entity": entity_ids,
                "data_type": {row.id for row in state.types},
            },
        )
        db.delete(model)
        # Like imports, deletion leaves one content-free receipt under the model's assigned domains.
        write_audit_event(
            db,
            AuditEvent(
                category="business",
                operation="delete",
                source="api",
                object_type="logical_data_model",
                object_id=str(model.id),
                subjects=(
                    (
                        (
                            AuditSubject(
                                "data_domain", str(model.data_domain_id), "primary"
                            ),
                        )
                        if model.data_domain_id is not None
                        else ()
                    )
                    + (
                        (
                            AuditSubject(
                                "application_domain",
                                str(model.application_domain_id),
                                "related"
                                if model.data_domain_id is not None
                                else "primary",
                            ),
                        )
                        if model.application_domain_id is not None
                        else ()
                    )
                )
                or (AuditSubject("user", str(actor.id), "primary"),),
                description=(
                    f"Logical Data Model {model.id} deleted; entities={len(state.entities)}, "
                    f"attributes={len(state.attributes)}, relationships={len(state.relationships)}, "
                    f"data_types={len(state.types)}."
                ),
            ),
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except (IntegrityError, StaleDataError):
        db.rollback()
        raise HTTPException(
            409,
            "This Logical Data Model or its contents are still referenced, or changed while deleting. Remove mappings, Business Rule links and cross-model references before trying again.",
        ) from None
    except OperationalError as error:
        db.rollback()
        if sqlstate(error) not in RETRYABLE_TRANSACTION_STATES:
            raise
        raise HTTPException(
            409, "The Logical Data Model changed while deleting. Reload and try again."
        ) from None
