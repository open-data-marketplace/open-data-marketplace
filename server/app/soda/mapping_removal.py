"""Break a saved Soda mapping and remove its imported quality evidence."""

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.authorization import policy
from app.data_quality import provider_writes
from app.soda import mapping_service as soda_service
from app.soda.configuration import SodaConnectionOptions
from app.soda.schemas import SodaCatalogMappingRead, SodaMappingRemoval
from app.source_systems.connection_service import _load, _require_idle
from app.source_systems.schemas import SourceSystemConnectionRead
from app.users.model import User


def delete_mapping_evidence(
    db: Session, source_id: int, datasource_id: str, catalog_id: int, actor: User
) -> None:
    """Translate the authorized Soda mapping into Quality's retained-evidence scope."""
    provider_writes.remove_provider_mapping_evidence(
        db,
        actor,
        provider_writes.ProviderMappingScope(
            identity=provider_writes.ProviderIdentity(
                "soda", f"source-system:{source_id}"
            ),
            datasource_id=datasource_id,
            catalog_asset_id=catalog_id,
        ),
    )


def break_mapping(
    source_id: int,
    datasource_id: str,
    request: SodaMappingRemoval,
    db: Session,
    actor: User,
) -> SodaCatalogMappingRead:
    policy.require_admin(actor)
    source, connection = _load(source_id, db, actor, for_update=True)
    if (
        source.source_type != "soda"
        or connection is None
        or connection.connector_type != "soda"
    ):
        raise HTTPException(404, "Saved Soda connection not found.")
    if connection.updated_at != request.revision:
        raise HTTPException(
            409, "Soda settings changed. Reload the mapping before trying again."
        )
    options = SourceSystemConnectionRead.model_validate(
        connection
    ).connection_options_json
    if (
        not isinstance(options, SodaConnectionOptions)
        or datasource_id not in options.datasource_ids
        or (options.catalog_asset_ids or {}).get(datasource_id)
        != request.catalog_asset_id
    ):
        raise HTTPException(409, "The selected Soda mapping is no longer saved.")
    _require_idle(source_id, db)
    set_audit_actor(db, actor)
    selection = options.model_dump(exclude_none=True)
    selection["datasource_ids"] = [
        identity for identity in options.datasource_ids if identity != datasource_id
    ]
    for key in ("catalog_asset_ids", "datasource_names", "catalog_mapping_issues"):
        if key in selection:
            selection[key].pop(datasource_id, None)
    if not selection["datasource_ids"]:
        selection = (
            {"business_rule_mapping": selection["business_rule_mapping"]}
            if options.business_rule_mapping
            else {}
        )
    try:
        delete_mapping_evidence(
            db, source_id, datasource_id, request.catalog_asset_id, actor
        )
        connection.connection_options_json = selection or None
        db.flush()
        result = soda_service.read_catalog_mapping(source_id, db, actor)
        db.commit()
        return result
    except SQLAlchemyError as error:
        db.rollback()
        raise HTTPException(
            503, "Unable to break the Soda mapping. No changes were saved."
        ) from error
