"""Exercise command-line password recovery against isolated PostgreSQL accounts."""

import os
import pty
import select
import subprocess
import sys
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.database.session import SessionLocal, engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token, hash_password, verify_password
from app.main import app
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database at Alembic head",
)


@pytest.fixture
def recovery_account():
    # Own one account so recovery tests never change a real administrator's credentials.
    username = f"recovery-{uuid4().hex}"
    with SessionLocal() as db, db.begin():
        user = User(
            username=username,
            email=f"{username}@example.test",
            password=hash_password("Old-Password9!"),
            role="admin",
            session_version=2,
        )
        db.add(user)
        db.flush()
        identifier = user.id
    try:
        yield username, identifier
    finally:
        with SessionLocal() as db, db.begin():
            db.execute(delete(User).where(User.id == identifier))


def test_command_resets_hash_preserves_admin_and_revokes_sessions(
    recovery_account, monkeypatch
):
    # The actual module entry point must persist recovery and reject the previous cookie.
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("OIDC_ENABLED", "false")
    username, identifier = recovery_account
    # A real terminal exercises hidden input without placing passwords in process arguments.
    master, terminal = pty.openpty()
    try:
        with subprocess.Popen(
            [sys.executable, "-m", "scripts.reset_password", username],
            stdin=terminal,
            stderr=terminal,
            stdout=subprocess.PIPE,
            start_new_session=True,
        ) as process:
            prompts = b""
            for expected in (b"New password: ", b"Confirm new password: "):
                while expected not in prompts:
                    assert select.select([master], [], [], 30)[0], (
                        "Recovery prompt timed out"
                    )
                    prompts += os.read(master, 4096)
                os.write(master, b"New-Password9!\n")
            output, _ = process.communicate(timeout=30)
            assert process.returncode == 0
            assert b"successfully" in output
            assert b"New-Password9!" not in output + prompts
    finally:
        os.close(master)
        os.close(terminal)
    with SessionLocal() as db:
        user = db.get_one(User, identifier)
        assert verify_password("New-Password9!", user.password)
        assert not verify_password("Old-Password9!", user.password)
        assert user.role == "admin"
        assert not user.is_disabled
        assert user.session_version == 3
    with TestClient(app, headers={"X-Marketplace-CSRF": "1"}) as client:
        client.cookies.set(
            SESSION_COOKIE, create_session_token(identifier, session_version=2)
        )
        assert client.get("/auth/me").status_code == 401
        client.cookies.clear()
        assert (
            client.post(
                "/auth/login",
                json={"username": username, "password": "Old-Password9!"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/auth/login",
                json={"username": username, "password": "New-Password9!"},
            ).status_code
            == 200
        )
