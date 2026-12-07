import traceback
from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from pydantic import SecretStr, ValidationError
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.credentials import decrypt_password
from app.source_systems import connection_service as service
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.source_systems.schemas import (
    MySQLConnectionOptions,
    SourceSystemConnectionCreate,
    SourceSystemConnectionUpdate,
    SourceSystemPasswordReplace,
)
from app.users.model import User

CONNECTION = {
    "connector_type": "mysql",
    "host": "mysql.example",
    "port": 3306,
    "username": "metadata_reader",
}
PASSWORD = "synthetic-connection-password"


@pytest.fixture
def context(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[MagicMock, User, SourceSystem], None, None]:
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    source = SourceSystem(
        id=3, code="mysql_test", name="MySQL test", source_type="mysql"
    )
    session = MagicMock()
    session.get.return_value = source
    connection = None

    def scalar(statement):
        # A connection fixture is not an active job; queue guards query a distinct model.
        entity = statement.column_descriptions[0]["entity"]
        if entity is SourceSystem:
            return source
        if entity is SourceSystemSyncRun:
            return None
        return connection

    def add(row):
        nonlocal connection
        connection = row
        row.id = 7

    session.scalar.side_effect = scalar
    session.add.side_effect = add
    yield session, User(id=1, role="admin"), source


def create(context):
    db, admin, _ = context
    return service.upsert_source_connection(
        3,
        SourceSystemConnectionCreate.model_validate(
            dict(**CONNECTION, password=PASSWORD)
        ),
        db,
        admin,
    )


@pytest.mark.usefixtures("connector_registry_drivers")
def test_create_stores_ciphertext_and_returns_only_redacted_settings(
    context, caplog: pytest.LogCaptureFixture
) -> None:
    db, _, _ = context
    response = create(context)
    connection = db.add.call_args.args[0]
    assert isinstance(connection, SourceSystemConnection)
    assert connection.encrypted_password is not None
    assert connection.encrypted_password != PASSWORD
    assert (
        decrypt_password(connection.encrypted_password).get_secret_value() == PASSWORD
    )
    assert PASSWORD not in repr(connection)
    assert response.credentials_configured
    assert response.credential_version == 1
    assert response.host == CONNECTION["host"]
    assert "password" not in response.model_dump()
    assert "encrypted_password" not in response.model_dump()
    assert PASSWORD not in repr(response)
    assert connection.encrypted_password not in response.model_dump_json()
    assert PASSWORD not in caplog.text
    db.commit.assert_called_once()


def test_upsert_and_patch_preserve_omitted_password_and_version(context) -> None:
    db, admin, _ = context
    create(context)
    connection = db.add.call_args.args[0]
    ciphertext = connection.encrypted_password
    # Operational edits keep the destination and preserve the credential version.
    service.upsert_source_connection(
        3,
        SourceSystemConnectionCreate.model_validate(
            dict(**CONNECTION, is_enabled=True)
        ),
        db,
        admin,
    )
    service.update_source_connection(
        3,
        SourceSystemConnectionUpdate(
            connection_options_json=MySQLConnectionOptions(connect_timeout=20)
        ),
        db,
        admin,
    )
    assert connection.encrypted_password == ciphertext
    assert connection.credential_version == 1


@pytest.mark.parametrize(
    "change",
    [
        {"host": "other.example"},
        {"port": 3307},
        {"username": "other_reader"},
        {"database_name": "other_database"},
        {"ssl_mode": "disabled"},
        {
            "connection_options_json": MySQLConnectionOptions(
                verify_server_certificate=False
            )
        },
    ],
)
def test_identity_change_cannot_reuse_saved_credentials(
    context, monkeypatch, change
) -> None:
    # Both save methods and the draft test refuse changes before mutation or connector execution.
    from app.source_systems import operations_service

    db, admin, _ = context
    create(context)
    connection = db.add.call_args.args[0]
    ciphertext = connection.encrypted_password
    proposed = SourceSystemConnectionCreate.model_validate({**CONNECTION, **change})
    connector_test = MagicMock()
    monkeypatch.setattr(operations_service, "_test_configuration", connector_test)
    with pytest.raises(HTTPException, match="requires a new credential") as draft_error:
        operations_service.test_source_draft_connection(3, proposed, db, admin)
    with pytest.raises(HTTPException, match="requires a new credential") as put_error:
        service.upsert_source_connection(3, proposed, db, admin)
    with pytest.raises(HTTPException, match="requires a new credential") as patch_error:
        service.update_source_connection(
            3, SourceSystemConnectionUpdate(**change), db, admin
        )
    assert (
        draft_error.value.status_code
        == put_error.value.status_code
        == patch_error.value.status_code
        == 422
    )
    connector_test.assert_not_called()
    db.commit.assert_called_once()
    assert connection.encrypted_password == ciphertext
    assert connection.credential_version == 1


def test_identity_change_uses_only_the_replacement_credential(
    context, monkeypatch
) -> None:
    # A new credential can be tested and saved atomically with the proposed destination.
    from app.source_systems import operations_service

    db, admin, _ = context
    create(context)
    proposed = SourceSystemConnectionCreate.model_validate(
        {**CONNECTION, "host": "replacement.example", "password": "replacement-fixture"}
    )
    connector_test = MagicMock()
    monkeypatch.setattr(operations_service, "_test_configuration", connector_test)
    operations_service.test_source_draft_connection(3, proposed, db, admin)
    configuration, credential, _, _ = connector_test.call_args.args
    assert configuration.host == proposed.host
    assert credential == proposed.password
    response = service.upsert_source_connection(3, proposed, db, admin)
    connection = db.add.call_args.args[0]
    assert response.host == proposed.host
    assert response.credential_version == 2
    assert decrypt_password(connection.encrypted_password) == proposed.password


@pytest.mark.usefixtures("connector_registry_drivers")
def test_upsert_can_create_without_credentials(context) -> None:
    db, admin, _ = context
    response = service.upsert_source_connection(
        3, SourceSystemConnectionCreate.model_validate(dict(**CONNECTION)), db, admin
    )
    assert not response.credentials_configured
    assert db.add.call_args.args[0].encrypted_password is None


@pytest.mark.usefixtures("connector_registry_drivers")
def test_replace_password_reencrypts_even_same_value_and_increments_version(
    context,
) -> None:
    db, admin, _ = context
    create(context)
    connection = db.add.call_args.args[0]
    old_ciphertext = connection.encrypted_password
    connection.last_connection_test_status = "succeeded"
    response = service.replace_source_password(
        3,
        SourceSystemPasswordReplace.model_validate(dict(password=PASSWORD)),
        db,
        admin,
    )
    assert connection.encrypted_password != old_ciphertext
    assert response.credential_version == connection.credential_version == 2
    assert (
        decrypt_password(connection.encrypted_password).get_secret_value() == PASSWORD
    )
    assert connection.last_connection_test_status is None
    response = service.upsert_source_connection(
        3,
        SourceSystemConnectionCreate.model_validate(
            dict(**CONNECTION, password="new-test-password")
        ),
        db,
        admin,
    )
    assert response.credential_version == 3
    assert (
        decrypt_password(connection.encrypted_password).get_secret_value()
        == "new-test-password"
    )


@pytest.mark.usefixtures("connector_registry_drivers")
def test_disable_preserves_connection_and_credentials(context) -> None:
    db, admin, _ = context
    create(context)
    connection = db.add.call_args.args[0]
    ciphertext = connection.encrypted_password
    connection.is_enabled = True
    response = service.delete_or_disable_source_connection(3, db, admin)
    assert not response.is_enabled
    assert connection.encrypted_password == ciphertext
    assert connection.credential_version == 1
    db.delete.assert_not_called()


@pytest.mark.parametrize(
    "role", ["guest", "steward", "data_domain_owner", "lead_data_steward"]
)
@pytest.mark.parametrize(
    "operation", ["read", "upsert", "update", "replace", "disable"]
)
def test_connection_operations_require_source_management(
    context, role, operation
) -> None:
    db, _, _ = context
    actor = User(id=2, role=role)
    with pytest.raises(HTTPException) as error:
        invoke(operation, db, actor)
    assert error.value.status_code == 403
    # Source metadata establishes domain scope; denial still precedes every credential read or write.
    assert all(call.args[0] is SourceSystem for call in db.get.call_args_list)
    assert all(
        call.args[0].column_descriptions[0]["entity"] is SourceSystem
        for call in db.scalar.call_args_list
    )
    db.add.assert_not_called()
    db.delete.assert_not_called()
    db.commit.assert_not_called()


def invoke(operation, db, actor):
    if operation == "read":
        return service.read_source_connection(3, db, actor)
    if operation == "upsert":
        return service.upsert_source_connection(
            3,
            SourceSystemConnectionCreate.model_validate(
                dict(**CONNECTION, password=PASSWORD)
            ),
            db,
            actor,
        )
    if operation == "update":
        return service.update_source_connection(
            3, SourceSystemConnectionUpdate(host="new.example"), db, actor
        )
    if operation == "replace":
        return service.replace_source_password(
            3,
            SourceSystemPasswordReplace.model_validate(dict(password=PASSWORD)),
            db,
            actor,
        )
    return service.delete_or_disable_source_connection(3, db, actor)


@pytest.mark.parametrize(
    "operation", ["read", "upsert", "update", "replace", "disable"]
)
def test_all_operations_require_an_existing_source(context, operation) -> None:
    db, admin, _ = context
    db.get.return_value = None
    db.scalar.side_effect = None
    db.scalar.return_value = None
    with pytest.raises(HTTPException) as error:
        invoke(operation, db, admin)
    assert error.value.status_code == 404
    db.commit.assert_not_called()


@pytest.mark.parametrize("operation", ["read", "update", "replace", "disable"])
def test_existing_connection_is_required_except_for_upsert(context, operation) -> None:
    db, admin, _ = context
    with pytest.raises(HTTPException) as error:
        invoke(operation, db, admin)
    assert error.value.status_code == 404
    db.commit.assert_not_called()


@pytest.mark.usefixtures("connector_registry_drivers")
def test_read_is_admin_only_and_never_decrypts(context, monkeypatch) -> None:
    db, admin, _ = context
    create(context)
    monkeypatch.delenv("ENCRYPTION_KEY")
    result = service.read_source_connection(3, db, admin)
    assert result.credentials_configured
    assert PASSWORD not in result.model_dump_json()


@pytest.mark.usefixtures("connector_registry_drivers")
def test_connector_must_match_and_must_be_supported(context) -> None:
    db, admin, source = context
    source.source_type = "sql_server"
    with pytest.raises(HTTPException, match="does not match"):
        create(context)
    source.source_type = "unsupported_db"
    with pytest.raises(HTTPException, match="Unsupported"):
        service.upsert_source_connection(
            3,
            SourceSystemConnectionCreate.model_validate(
                dict(**{**CONNECTION, "connector_type": "unsupported_db"})
            ),
            db,
            admin,
        )
    db.commit.assert_not_called()


@pytest.mark.parametrize("operation", ["upsert", "update", "replace"])
@pytest.mark.usefixtures("connector_registry_drivers")
def test_existing_connection_type_is_checked_on_writes(context, operation) -> None:
    db, admin, source = context
    create(context)
    source.source_type = "sql_server"
    db.commit.reset_mock()
    with pytest.raises(HTTPException, match="does not match"):
        invoke(operation, db, admin)
    db.commit.assert_not_called()


@pytest.mark.usefixtures("connector_registry_drivers")
def test_invalid_key_does_not_change_credentials_or_commit(
    context, monkeypatch
) -> None:
    db, admin, _ = context
    create(context)
    connection = db.add.call_args.args[0]
    ciphertext = connection.encrypted_password
    db.commit.reset_mock()
    monkeypatch.setenv("ENCRYPTION_KEY", "invalid-test-key")
    with pytest.raises(HTTPException) as error:
        service.replace_source_password(
            3,
            SourceSystemPasswordReplace.model_validate(dict(password=PASSWORD)),
            db,
            admin,
        )
    assert error.value.status_code == 503
    assert "ENCRYPTION_KEY" in str(error.value)
    assert "invalid-test-key" not in str(error.value)
    assert PASSWORD not in "".join(traceback.format_exception(error.value))
    assert connection.encrypted_password == ciphertext
    assert connection.credential_version == 1
    db.commit.assert_not_called()


@pytest.mark.usefixtures("connector_registry_drivers")
def test_missing_key_prevents_initial_credential_storage(context, monkeypatch) -> None:
    db, _, _ = context
    monkeypatch.delenv("ENCRYPTION_KEY")
    with pytest.raises(HTTPException) as error:
        create(context)
    assert error.value.status_code == 503
    assert PASSWORD not in str(error.value)
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize("exception_type", [IntegrityError, OperationalError])
@pytest.mark.usefixtures("connector_registry_drivers")
def test_database_errors_rollback_and_never_echo_secrets(
    context, exception_type, caplog: pytest.LogCaptureFixture
) -> None:
    db, _, _ = context
    db.commit.side_effect = exception_type(
        "private-sql", {"password": PASSWORD}, Exception(PASSWORD)
    )
    with pytest.raises(HTTPException) as error:
        create(context)
    assert error.value.status_code == (409 if exception_type is IntegrityError else 503)
    assert PASSWORD not in "".join(traceback.format_exception(error.value))
    assert "private-sql" not in str(error.value)
    assert PASSWORD not in caplog.text
    db.rollback.assert_called_once()


@pytest.mark.parametrize("value", ["", " ", "\t\n"])
def test_password_write_schemas_reject_blank_values(value) -> None:
    for schema, payload in (
        (SourceSystemPasswordReplace, {}),
        (SourceSystemConnectionCreate, CONNECTION),
    ):
        with pytest.raises(ValidationError, match="Password must not be blank"):
            schema.model_validate({**payload, "password": value})


@pytest.mark.parametrize(
    "options",
    [
        {"password": PASSWORD},
        {"connection_url": f"mysql://reader:{PASSWORD}@host"},
        {"allow_local_infile": True},
        {"init_command": "unsafe SQL"},
        {"ssl_disabled": True},
        {"connect_timeout": "10"},
        {"connect_timeout": True},
        {"read_timeout": 0},
        {"write_timeout": -1},
        {"charset": f"mysql://reader:{PASSWORD}@host"},
        {"ssl_ca": "https://example/ca"},
        {"ssl_ca": "/etc/../private-ca"},
        {"verify_server_certificate": "false"},
    ],
)
def test_mysql_options_strictly_reject_unsafe_or_unknown_values(options) -> None:
    with pytest.raises(ValidationError) as error:
        SourceSystemConnectionCreate.model_validate(
            dict(**CONNECTION, password=PASSWORD, connection_options_json=options)
        )
    assert PASSWORD not in str(error.value)
    assert PASSWORD not in repr(error.value)
    assert PASSWORD not in error.value.json()


def test_rejected_passwords_do_not_leak_through_structured_validation_errors() -> None:
    for schema, values in (
        (SourceSystemConnectionUpdate, {"password": PASSWORD}),
        (SourceSystemPasswordReplace, {"password": PASSWORD, "unexpected": PASSWORD}),
        (
            SourceSystemConnectionCreate,
            {**CONNECTION, "password": PASSWORD, "port": PASSWORD},
        ),
    ):
        with pytest.raises(ValidationError) as error:
            schema.model_validate(values)
        assert PASSWORD not in str(error.value)
        assert PASSWORD not in repr(error.value)
        assert PASSWORD not in error.value.json()
        assert all(item.get("input") is None for item in error.value.errors())


@pytest.mark.usefixtures("connector_registry_drivers")
def test_safe_mysql_options_are_explicit_and_persisted(context) -> None:
    db, admin, _ = context
    options = MySQLConnectionOptions(
        connect_timeout=10,
        read_timeout=20,
        write_timeout=30,
        charset="utf8mb4",
        ssl_ca="/etc/ssl/certs/mysql-ca.pem",
        verify_server_certificate=True,
    )
    response = service.upsert_source_connection(
        3,
        SourceSystemConnectionCreate.model_validate(
            dict(**CONNECTION, connection_options_json=options)
        ),
        db,
        admin,
    )
    connection = db.add.call_args.args[0]
    assert connection.connection_options_json == options.model_dump()
    assert response.connection_options_json == options
    service.update_source_connection(
        3, SourceSystemConnectionUpdate(connection_options_json=None), db, admin
    )
    assert connection.connection_options_json is None


@pytest.mark.usefixtures("connector_registry_drivers")
def test_active_run_blocks_configuration_and_credential_changes(context):
    # Active scans retain the exact connection inputs read at claim time, including queued credentials.
    db, admin, _ = context
    create(context)
    connection = db.add.call_args.args[0]
    before = (
        connection.encrypted_password,
        connection.credential_version,
        connection.host,
    )
    original = db.scalar.side_effect
    db.scalar.side_effect = lambda statement: (
        42
        if statement.column_descriptions[0]["entity"] is SourceSystemSyncRun
        else original(statement)
    )
    for operation in (
        lambda: service.update_source_connection(
            3, SourceSystemConnectionUpdate(host="other.example"), db, admin
        ),
        lambda: service.replace_source_password(
            3,
            SourceSystemPasswordReplace(password=SecretStr("new-synthetic-password")),
            db,
            admin,
        ),
        lambda: service.delete_or_disable_source_connection(3, db, admin),
    ):
        with pytest.raises(HTTPException) as error:
            operation()
        assert error.value.status_code == 409
        assert (
            connection.encrypted_password,
            connection.credential_version,
            connection.host,
        ) == before
