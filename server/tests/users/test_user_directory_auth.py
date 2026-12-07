"""Keep directory metadata behind sign-in on legacy and prefixed API routes."""

from collections.abc import Generator
from typing import Literal
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.database.session import get_db
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.main import app
from app.users.model import User

DIRECTORY_PATHS = (
    "/users",
    "/users/search",
    "/users/identities?ids=1",
    "/users/1",
    "/users/1/owned-entities?collection=data-products",
)


@pytest.fixture
def directory_session() -> Generator[MagicMock, None, None]:
    # Isolate directory queries while exercising the real cookie authentication.
    session = MagicMock()
    app.dependency_overrides[get_db] = lambda: session
    try:
        yield session
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("path", DIRECTORY_PATHS)
@pytest.mark.parametrize("prefix", ["", "/api"])
@pytest.mark.parametrize(
    "credential", ["missing", "invalid", "expired", "deleted-user"]
)
def test_directory_rejects_unauthenticated_requests(
    directory_session: MagicMock, path: str, prefix: str, credential: str
) -> None:
    # Missing, unusable, and orphaned sessions must never load directory metadata.
    directory_session.get.return_value = None
    client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    if credential != "missing":
        token = (
            "invalid-session"
            if credential == "invalid"
            else create_session_token(1, now=0)
            if credential == "expired"
            else create_session_token(1)
        )
        client.cookies.set(SESSION_COOKIE, token)
    response = client.get(f"{prefix}{path}")

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}
    directory_session.scalar.assert_not_called()
    directory_session.scalars.assert_not_called()
    directory_session.execute.assert_not_called()
    if credential == "deleted-user":
        directory_session.get.assert_called_once_with(User, 1)
    else:
        directory_session.get.assert_not_called()


@pytest.mark.parametrize("path", DIRECTORY_PATHS)
@pytest.mark.parametrize("prefix", ["", "/api"])
@pytest.mark.parametrize("role", ["guest", "admin"])
def test_signed_in_users_keep_directory_access(
    directory_session: MagicMock,
    path: str,
    prefix: str,
    role: Literal["guest", "admin"],
) -> None:
    # Directory discovery remains shared by guests and admins after sign-in.
    reader = User(
        session_version=0,
        id=1,
        username="reader",
        firstname="Directory",
        lastname="Reader",
        email="reader@example.test",
        role=role,
    )
    reader.domain_responsibilities = []
    directory_session.get.return_value = reader
    directory_session.scalar.return_value = 0
    directory_session.scalars.return_value.all.return_value = [reader]
    directory_session.execute.return_value.all.return_value = []
    directory_session.execute.return_value.scalars.return_value.all.return_value = []
    if path == "/users/1":
        # Profile previews include the reader plus counts for six owned collections.
        directory_session.scalar.side_effect = [reader, 0, 0, 0, 0, 0, 0]

    client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    client.cookies.set(SESSION_COOKIE, create_session_token(reader.id))
    response = client.get(f"{prefix}{path}")

    assert response.status_code == 200, response.text
    directory_session.get.assert_any_call(User, reader.id)
