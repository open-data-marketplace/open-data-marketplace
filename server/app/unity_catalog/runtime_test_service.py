"""Authorized draft/saved runtime tests reuse encrypted Source credentials without writing configuration."""

from contextlib import closing
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from pydantic import SecretStr
from sqlalchemy.orm import Session

from app.core.config import EncryptionConfigurationError
from app.core.credentials import CredentialDecryptionError, decrypt_password
from app.source_systems.access import require_source_creation
from app.source_systems.connection_identity import require_fresh_credential
from app.source_systems.connection_service import (
    _load,
    _require_compatible,
    _require_connection,
)
from app.source_systems.schemas import (
    SourceSystemConnectionCreate,
    SourceSystemConnectionRead,
)
from app.unity_catalog.configuration import (
    UnityCatalogConnectionOptions,
    validate_runtime_host,
)
from app.unity_catalog.lineage.runtime import RuntimeLineageSqlClient, result_error
from app.unity_catalog.runtime_schemas import RuntimeLineageTestResult
from app.unity_catalog.statement_client import RuntimeQueryError
from app.users.model import User


def test_runtime_connection(
    db: Session,
    actor: User,
    data: SourceSystemConnectionCreate | None,
    system_id: int | None = None,
) -> RuntimeLineageTestResult:
    # Both draft and saved paths enforce the same Source management boundary as REST tests.
    ciphertext = None
    if system_id is not None:
        source, stored = _load(system_id, db, actor)
        stored = _require_connection(stored)
        if data is not None:
            _require_compatible(source, data.connector_type)
        values = SourceSystemConnectionRead.model_validate(stored).model_dump()
        if data is not None:
            values.update(data.model_dump(exclude_unset=True))
        configuration = SourceSystemConnectionCreate.model_validate(
            values, extra="ignore"
        )
        if data is not None:
            require_fresh_credential(stored, configuration, data.password)
        ciphertext = stored.encrypted_password
    else:
        require_source_creation(db, actor)
        if data is None or data.password is None:
            raise HTTPException(422, "A draft credential is required")
        configuration = data
    options = configuration.connection_options_json
    if (
        configuration.connector_type != "unity_catalog"
        or not isinstance(options, UnityCatalogConnectionOptions)
        or not options.import_runtime_lineage
    ):
        raise HTTPException(
            422, "Enable runtime lineage for a Databricks connection before testing"
        )
    try:
        validate_runtime_host(configuration.host, options)
    except ValueError:
        raise HTTPException(
            422, "Runtime lineage requires a Databricks HTTPS connection"
        ) from None
    db.rollback()
    try:
        token = (data.password if data is not None else None) or (
            decrypt_password(ciphertext) if ciphertext else SecretStr("")
        )
    except (EncryptionConfigurationError, CredentialDecryptionError):
        raise HTTPException(503, "Source credentials are unavailable") from None
    if not token.get_secret_value():
        raise HTTPException(422, "Source credentials are required")
    try:
        with closing(
            RuntimeLineageSqlClient(
                configuration.host, configuration.port, token, options
            )
        ) as client:
            if not options.sql_table_lineage and not options.sql_column_lineage:
                raise HTTPException(
                    422, "Select table or column runtime lineage before testing"
                )
            rows = client.test(
                datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1),
                table=options.sql_table_lineage,
                column=options.sql_column_lineage,
            )
        return RuntimeLineageTestResult(
            success=True,
            code="success" if rows else "empty",
            rows=len(rows),
            message="Runtime lineage query succeeded."
            if rows
            else "Runtime lineage query succeeded; no recent events returned.",
            action="Runtime lineage is available for the configured warehouse.",
        )
    except RuntimeQueryError as error:
        return result_error(error)
