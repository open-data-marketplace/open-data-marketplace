"""Credential persistence against an isolated PostgreSQL 8 database."""

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import delete, select

from app.core.credentials import decrypt_password
from app.core.database.session import SessionLocal, engine
from app.source_systems import connection_service as service
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.source_systems.schemas import (
    MySQLConnectionOptions,
    SourceSystemConnectionCreate,
    SourceSystemConnectionUpdate,
    SourceSystemPasswordReplace,
)
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)

CONNECTION = {
    "connector_type": "mysql",
    "host": "mysql.example",
    "port": 3306,
    "username": "metadata_reader",
}
ADMIN = User(id=1, role="admin")


@pytest.fixture
def source_id(monkeypatch: pytest.MonkeyPatch) -> Generator[int, None, None]:
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    with SessionLocal() as db:
        code = f"credential_test_{uuid4().hex}"
        source = SourceSystem(code=code, name=code, source_type="mysql")
        db.add(source)
        db.commit()
        system_id = source.id
    try:
        yield system_id
    finally:
        with SessionLocal() as db:
            db.execute(
                delete(SourceSystemConnection).where(
                    SourceSystemConnection.source_system_id == system_id
                )
            )
            db.execute(delete(SourceSystem).where(SourceSystem.id == system_id))
            db.commit()


def test_persisted_credentials_are_encrypted_and_all_responses_are_redacted(
    source_id: int,
) -> None:
    original = "synthetic-original-database-password"
    replacement = "synthetic-replacement-database-password"
    with SessionLocal() as db:
        created = service.upsert_source_connection(
            source_id,
            SourceSystemConnectionCreate.model_validate(
                dict(**CONNECTION, password=original)
            ),
            db,
            ADMIN,
        )
    with SessionLocal() as db:
        connection = db.scalars(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == source_id
            )
        ).one()
        ciphertext = connection.encrypted_password
        assert ciphertext and original not in ciphertext
        assert decrypt_password(ciphertext).get_secret_value() == original
        assert connection.credential_version == 1
        updated = service.upsert_source_connection(
            source_id,
            SourceSystemConnectionCreate.model_validate(
                dict(**CONNECTION, is_enabled=True)
            ),
            db,
            ADMIN,
        )
        assert connection.encrypted_password == ciphertext
        patched = service.update_source_connection(
            source_id,
            SourceSystemConnectionUpdate(
                connection_options_json=MySQLConnectionOptions(connect_timeout=15),
                is_enabled=True,
            ),
            db,
            ADMIN,
        )
        assert connection.encrypted_password == ciphertext
        replaced = service.replace_source_password(
            source_id,
            SourceSystemPasswordReplace.model_validate(dict(password=replacement)),
            db,
            ADMIN,
        )
        assert connection.encrypted_password != ciphertext
        assert connection.encrypted_password is not None
        assert connection.credential_version == replaced.credential_version == 2
        assert (
            decrypt_password(connection.encrypted_password).get_secret_value()
            == replacement
        )
        read = service.read_source_connection(source_id, db, ADMIN)
        disabled = service.delete_or_disable_source_connection(source_id, db, ADMIN)
        assert not disabled.is_enabled
        assert disabled.credentials_configured
        for response in (created, updated, patched, replaced, read, disabled):
            serialized = response.model_dump_json()
            assert original not in serialized
            assert replacement not in serialized
            assert ciphertext not in serialized
            assert connection.encrypted_password not in serialized
            assert "password" not in response.model_dump()
            assert "encrypted_password" not in response.model_dump()
    with SessionLocal() as db:
        stored = db.get(SourceSystemConnection, created.id)
        assert stored is not None and stored.credentials_configured
        assert stored.encrypted_password is not None
        assert not stored.is_enabled
        assert stored.credential_version == 2
        assert (
            decrypt_password(stored.encrypted_password).get_secret_value()
            == replacement
        )


@pytest.mark.parametrize("legacy", [False, True])
def test_soda_reuses_encrypted_storage_and_preserves_omitted_credential(
    source_id: int,
    legacy: bool,
) -> None:
    with SessionLocal() as db:
        source = db.get_one(SourceSystem, source_id)
        source.source_type = "soda"
        db.commit()
        settings = {
            "connector_type": "soda",
            "host": "cloud.soda.io",
            "port": 443,
            "is_enabled": True,
            **({} if legacy else {"username": "synthetic-soda-id"}),
        }
        secret = "synthetic-soda-id:synthetic-secret" if legacy else "synthetic-secret"
        service.upsert_source_connection(
            source_id,
            SourceSystemConnectionCreate.model_validate(
                {**settings, "password": secret}
            ),
            db,
            ADMIN,
        )
    with SessionLocal() as db:
        stored = db.scalars(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == source_id
            )
        ).one()
        ciphertext = stored.encrypted_password
        assert ciphertext is not None
        assert decrypt_password(ciphertext).get_secret_value() == secret
        read = service.upsert_source_connection(
            source_id,
            SourceSystemConnectionCreate.model_validate(settings),
            db,
            ADMIN,
        )
        assert stored.encrypted_password == ciphertext
        assert read.username == ("token" if legacy else "synthetic-soda-id")
        assert read.credentials_configured
        assert read.connection_options_json is None
        assert "synthetic-secret" not in read.model_dump_json()
        assert ciphertext not in read.model_dump_json()
        # Replacing both fields upgrades a legacy connection without changing its Source System or schema.
        replaced = service.upsert_source_connection(
            source_id,
            SourceSystemConnectionCreate.model_validate(
                {
                    **settings,
                    "username": "replacement-soda-id",
                    "password": "replacement-soda-secret",
                }
            ),
            db,
            ADMIN,
        )
        assert replaced.username == "replacement-soda-id"
        assert replaced.credential_version == 2
        assert stored.encrypted_password is not None
        assert (
            decrypt_password(stored.encrypted_password).get_secret_value()
            == "replacement-soda-secret"
        )
        assert "replacement-soda-secret" not in replaced.model_dump_json()


def test_concurrent_password_replacements_do_not_lose_version_increments(
    source_id: int,
) -> None:
    with SessionLocal() as db:
        service.upsert_source_connection(
            source_id,
            SourceSystemConnectionCreate.model_validate(
                dict(**CONNECTION, password="initial-test-password")
            ),
            db,
            ADMIN,
        )
    barrier = Barrier(2)

    def replace(index: int) -> int:
        with SessionLocal() as db:
            barrier.wait(timeout=10)
            return service.replace_source_password(
                source_id,
                SourceSystemPasswordReplace.model_validate(
                    dict(password=f"replacement-test-{index}")
                ),
                db,
                ADMIN,
            ).credential_version

    with ThreadPoolExecutor(max_workers=2) as executor:
        versions = list(executor.map(replace, (1, 2)))
    # A post-commit refresh may already observe the other writer's version.
    assert set(versions) <= {2, 3}
    with SessionLocal() as db:
        assert (
            service.read_source_connection(source_id, db, ADMIN).credential_version == 3
        )
