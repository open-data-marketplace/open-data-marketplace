"""Scoped source-manager connection management; connector execution is separate."""

from fastapi import HTTPException
from pydantic import JsonValue, SecretStr, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.assets.service import _commit
from app.audit.service import set_audit_actor
from app.core.config import EncryptionConfigurationError
from app.core.credentials import encrypt_password
from app.soda.configuration import SodaConnectionOptions
from app.source_systems.access import (
    require_source_management,
    require_source_operation,
)
from app.source_systems.connection_identity import require_fresh_credential
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.source_systems.schemas import (
    SourceSystemConnectionCreate,
    SourceSystemConnectionRead,
    SourceSystemConnectionUpdate,
    SourceSystemPasswordReplace,
)
from app.source_systems.service import (
    get_source_system,
)
from app.users.model import User

MANAGE_CONNECTION_MESSAGE = "You cannot manage source system connections"


def _load(
    system_id: int,
    db: Session,
    current_user: User,
    *,
    for_update: bool = False,
    for_scan: bool = False,
) -> tuple[SourceSystem, SourceSystemConnection | None]:
    if for_update:
        # Serialize writes on the parent even before a connection row exists.
        system = db.scalar(
            select(SourceSystem)
            .where(SourceSystem.id == system_id)
            .with_for_update(of=SourceSystem)
            .execution_options(populate_existing=True)
        )
        if system is None:
            raise HTTPException(status_code=404, detail="Source system not found")
    else:
        system = get_source_system(system_id, db)
    # Scans reuse saved settings without exposing configuration-management authority.
    if for_scan:
        require_source_operation(db, current_user, system)
    else:
        require_source_management(db, current_user, system)
    connection = db.scalar(
        select(SourceSystemConnection)
        .where(SourceSystemConnection.source_system_id == system_id)
        .execution_options(populate_existing=True)
    )
    return system, connection


def _require_idle(system_id: int, db: Session) -> None:
    # Connection/credential writes wait for active jobs, while source-locking reads and draft edits remain usable.
    from app.source_systems.model import SourceSystemSyncRun

    if db.scalar(
        select(SourceSystemSyncRun.id)
        .where(
            SourceSystemSyncRun.source_system_id == system_id,
            SourceSystemSyncRun.status.in_(("queued", "running")),
        )
        .limit(1)
    ):
        raise HTTPException(
            409,
            "Finish active source jobs before changing its connection or credentials",
        )


def _require_connection(
    connection: SourceSystemConnection | None,
) -> SourceSystemConnection:
    if connection is None:
        raise HTTPException(
            status_code=404, detail="Source system connection not found"
        )
    return connection


def _require_native_warehouse(
    system: SourceSystem,
    data: SourceSystemConnectionCreate | SourceSystemConnectionRead,
) -> None:
    # Databricks-native Sources must retain SQL access; REST-only Sources keep their optional warehouse behavior.
    if system.source_type != "databricks_unity_catalog":
        return
    from app.unity_catalog.configuration import UnityCatalogConnectionOptions

    options = data.connection_options_json
    if (
        not isinstance(options, UnityCatalogConnectionOptions)
        or not options.sql_enrichment_enabled
        or not options.sql_warehouse_id
    ):
        raise HTTPException(
            422,
            "Unity Catalog Databricks-native requires SQL Warehouse enrichment and a SQL warehouse ID",
        )


def _require_compatible(system: SourceSystem, connector_type: str) -> None:
    from app.connectors import create_default_registry

    profile = create_default_registry().configuration(connector_type)
    supported_sources = profile.source_types if profile else None
    if supported_sources is None:
        raise HTTPException(status_code=422, detail="Unsupported connector type")
    if system.source_type not in supported_sources:
        raise HTTPException(
            status_code=422, detail="Connector type does not match source system type"
        )


def _encrypt(password: SecretStr) -> str:
    try:
        return encrypt_password(password)
    except EncryptionConfigurationError:
        raise HTTPException(
            status_code=503,
            detail="Credential encryption is not configured; check ENCRYPTION_KEY",
        ) from None


def _save(
    db: Session, connection: SourceSystemConnection, *, commit: bool = True
) -> SourceSystemConnectionRead:
    try:
        if commit:
            _commit(db, connection, "Source system connection could not be saved")
        else:
            db.flush()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=503, detail="Source system connection could not be saved"
        ) from None
    return SourceSystemConnectionRead.model_validate(connection)


def _clear_connection_test(connection: SourceSystemConnection) -> None:
    connection.last_connection_test_at = None
    connection.last_connection_test_status = None
    connection.last_connection_test_message = None


def _unverified_soda_options(
    connection: SourceSystemConnection,
) -> dict[str, JsonValue] | None:
    # Keep the selections and rule settings, but stop scans until the new credential is mapped.
    if connection.connection_options_json is None:
        return None
    return {
        key: value
        for key, value in connection.connection_options_json.items()
        if key not in {"catalog_asset_ids", "catalog_mapping_issues"}
    }


def read_source_connection(
    system_id: int, db: Session, current_user: User
) -> SourceSystemConnectionRead:
    _, connection = _load(system_id, db, current_user)
    return SourceSystemConnectionRead.model_validate(_require_connection(connection))


def upsert_source_connection(
    system_id: int,
    data: SourceSystemConnectionCreate,
    db: Session,
    current_user: User,
    *,
    commit: bool = True,
) -> SourceSystemConnectionRead:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    system, connection = _load(system_id, db, current_user, for_update=True)
    _require_idle(system_id, db)
    _require_compatible(system, data.connector_type)
    _require_native_warehouse(system, data)
    if connection is not None:
        require_fresh_credential(connection, data, data.password)
    from app.soda.mapping_service import validate_mapping_for_save

    options = (
        validate_mapping_for_save(system_id, data, db, current_user)
        if data.connector_type == "soda"
        else data.connection_options_json
    )
    ciphertext = _encrypt(data.password) if data.password is not None else None
    values = data.model_dump(exclude={"connection_options_json"})
    values["connection_options_json"] = (
        options.model_dump(exclude_none=True) if options is not None else None
    )
    if (
        data.connector_type == "soda"
        and connection is not None
        and connection.connector_type == "soda"
        and "connection_options_json" not in data.model_fields_set
    ):
        # Connection-only saves do not contact Soda for catalog metadata.
        values["connection_options_json"] = (
            _unverified_soda_options(connection)
            if ciphertext is not None
            or (data.host, data.port, data.username)
            != (connection.host, connection.port, connection.username)
            else connection.connection_options_json
        )
    if connection is None:
        connection = SourceSystemConnection(
            source_system_id=system.id,
            encrypted_password=ciphertext,
            credential_version=1,
            **values,
        )
        db.add(connection)
    else:
        for field, value in values.items():
            setattr(connection, field, value)
        if ciphertext is not None:
            connection.encrypted_password = ciphertext
            connection.credential_version += 1
        _clear_connection_test(connection)
    return _save(db, connection, commit=commit)


def update_source_connection(
    system_id: int,
    data: SourceSystemConnectionUpdate,
    db: Session,
    current_user: User,
    *,
    purge_removed_soda_mappings: bool = False,
) -> SourceSystemConnectionRead:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    system, existing = _load(system_id, db, current_user, for_update=True)
    _require_idle(system_id, db)
    connection = _require_connection(existing)
    _require_compatible(system, data.connector_type or connection.connector_type)
    values = data.model_dump(exclude_unset=True, exclude={"connection_options_json"})
    if "connection_options_json" in data.model_fields_set:
        values["connection_options_json"] = (
            data.connection_options_json.model_dump(exclude_none=True)
            if data.connection_options_json is not None
            else None
        )
        # Older Source System clients edit catalogue selections without sending rule mappings.
        if (
            isinstance(data.connection_options_json, SodaConnectionOptions)
            and "business_rule_mapping"
            not in data.connection_options_json.model_fields_set
            and isinstance(stored := connection.connection_options_json, dict)
            and (mapping := stored.get("business_rule_mapping")) is not None
        ):
            values["connection_options_json"] = {
                **data.connection_options_json.model_dump(exclude_none=True),
                "business_rule_mapping": mapping,
            }
    # Validate the complete patched configuration before mutating its stored settings.
    merged = SourceSystemConnectionRead.model_validate(connection).model_dump(
        include={
            "connector_type",
            "host",
            "port",
            "database_name",
            "username",
            "connection_options_json",
            "ssl_mode",
            "is_enabled",
        }
    )
    try:
        validated = SourceSystemConnectionCreate.model_validate({**merged, **values})
    except ValidationError:
        raise HTTPException(
            422, "Invalid connector-specific connection configuration"
        ) from None
    _require_native_warehouse(system, validated)
    require_fresh_credential(connection, validated, None)
    from app.soda.mapping_service import validate_mapping_for_save

    mapping_only = validated.connector_type == "soda" and set(values) == {
        "connection_options_json"
    }
    if validated.connector_type == "soda":
        if "connection_options_json" in values:
            options = validate_mapping_for_save(
                system_id,
                validated,
                db,
                current_user,
                allow_partial_selection=purge_removed_soda_mappings,
            )
            if purge_removed_soda_mappings:
                from app.soda.mapping_removal import (
                    delete_mapping_evidence,
                )

                previous = SourceSystemConnectionRead.model_validate(
                    connection
                ).connection_options_json
                if isinstance(previous, SodaConnectionOptions):
                    # The last target normalizes to no options; its previously saved evidence still needs removal.
                    retained_datasources = (
                        set(options.datasource_ids) if options else set()
                    )
                    retained_targets = options.target_connections if options else None
                    retained_catalogs = {
                        identity
                        for target in retained_targets or []
                        for identity in target.selected_catalog_ids
                    }
                    try:
                        for datasource, catalog in (
                            previous.catalog_asset_ids or {}
                        ).items():
                            if (
                                datasource not in retained_datasources
                                or catalog not in retained_catalogs
                            ):
                                delete_mapping_evidence(
                                    db, system_id, datasource, catalog, current_user
                                )
                    except SQLAlchemyError as error:
                        db.rollback()
                        raise HTTPException(
                            503,
                            "Unable to remove Soda evidence. No changes were saved.",
                        ) from error
            values["connection_options_json"] = (
                options.model_dump(exclude_none=True) if options else None
            )
        elif (validated.host, validated.port, validated.username) != (
            connection.host,
            connection.port,
            connection.username,
        ):
            values["connection_options_json"] = _unverified_soda_options(connection)
    if values:
        for field, value in values.items():
            setattr(connection, field, value)
        if not mapping_only:
            _clear_connection_test(connection)
    return _save(db, connection)


def replace_source_password(
    system_id: int,
    data: SourceSystemPasswordReplace,
    db: Session,
    current_user: User,
) -> SourceSystemConnectionRead:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    system, existing = _load(system_id, db, current_user, for_update=True)
    _require_idle(system_id, db)
    connection = _require_connection(existing)
    _require_compatible(system, connection.connector_type)
    ciphertext = _encrypt(data.password)
    connection.encrypted_password = ciphertext
    connection.credential_version += 1
    if connection.connector_type == "soda":
        # A changed provider identity requires explicit configuration validation before future scans.
        connection.connection_options_json = _unverified_soda_options(connection)
    _clear_connection_test(connection)
    return _save(db, connection)


def delete_or_disable_source_connection(
    system_id: int, db: Session, current_user: User
) -> SourceSystemConnectionRead:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    _, existing = _load(system_id, db, current_user, for_update=True)
    _require_idle(system_id, db)
    connection = _require_connection(existing)
    connection.is_enabled = False
    return _save(db, connection)
