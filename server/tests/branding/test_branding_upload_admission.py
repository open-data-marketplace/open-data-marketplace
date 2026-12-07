"""Prove the branding route admits authorized, bounded bodies before parsing files."""

import asyncio
from collections.abc import AsyncIterator
from tempfile import SpooledTemporaryFile
from unittest.mock import MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.orm import Session

from app.branding import router, service
from app.core.database.session import get_db
from app.core.dependencies import SESSION_COOKIE, get_current_user
from app.core.security import create_session_token
from app.main import app
from app.users.model import User

BOUNDARY = "fixture-boundary"
CONTENT_TYPE = f"multipart/form-data; boundary={BOUNDARY}"
PART = (
    f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="file"; filename="logo.png"\r\n'
    "Content-Type: image/png\r\n\r\n"
).encode()
END = f"\r\n--{BOUNDARY}--\r\n".encode()


@pytest.fixture
def database(monkeypatch):
    # Exercise the actual routes without writing account or branding data.
    db = MagicMock(spec=Session)
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    return db


@pytest.mark.parametrize(
    "path", ["/admin/branding/assets/logo", "/api/admin/branding/assets/logo"]
)
@pytest.mark.parametrize("role", [None, "guest"])
def test_unauthorized_request_does_not_read_multipart(
    database, monkeypatch, path, role
):
    # A transport that could keep sending chunks is never consumed or spooled.
    headers = {"Content-Type": CONTENT_TYPE, "X-Marketplace-CSRF": "1"}
    if role is not None:
        database.get.return_value = User(id=3, role=role, session_version=0)
        headers["Cookie"] = f"{SESSION_COOKIE}={create_session_token(3)}"
    parser = MagicMock()
    monkeypatch.setattr(router, "BrandingMultipartParser", parser)

    async def unread_body() -> AsyncIterator[bytes]:
        pytest.fail("Authentication must precede request-body reads")
        yield b""  # pragma: no cover

    async def send():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            return await client.post(path, headers=headers, content=unread_body())

    response = asyncio.run(send())
    assert response.status_code == (403 if role else 401)
    parser.assert_not_called()


@pytest.mark.parametrize("declared_length", [None, "512", "2048"])
def test_admin_body_limit_stops_stream_and_closes_partial_files(
    database, monkeypatch, declared_length
):
    # False or absent lengths cannot bypass the streaming budget or orphan a spooled file.
    monkeypatch.setitem(
        app.dependency_overrides, get_current_user, lambda: User(id=1, role="admin")
    )
    monkeypatch.setattr(router, "MAX_UPLOAD_BODY_BYTES", 1024)
    monkeypatch.setattr(router.MultiPartParser, "spool_max_size", 16)
    write = MagicMock()
    monkeypatch.setattr(service, "upload", write)
    files = []
    yielded = []

    def track_file(*args, **kwargs):
        file = SpooledTemporaryFile(*args, **kwargs)
        files.append(file)
        return file

    monkeypatch.setattr("starlette.formparsers.SpooledTemporaryFile", track_file)
    headers = {"Content-Type": CONTENT_TYPE}
    if declared_length is not None:
        headers["Content-Length"] = declared_length

    async def chunks() -> AsyncIterator[bytes]:
        for index, chunk in enumerate([PART + b"a" * 256, b"b" * 1024, END]):
            yielded.append(index)
            yield chunk

    async def send():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            return await client.post(
                "/api/admin/branding/assets/logo", headers=headers, content=chunks()
            )

    response = asyncio.run(send())
    assert response.status_code == 413
    if declared_length == "2048":
        assert yielded == [] and files == []
    else:
        assert yielded == [0, 1]
        assert len(files) == 1 and files[0].closed
    write.assert_not_called()


def test_single_file_contract_and_exact_image_limit(database, monkeypatch):
    # Keep a browser-compatible form and reject extra parts before decoding or writing.
    monkeypatch.setitem(
        app.dependency_overrides, get_current_user, lambda: User(id=1, role="admin")
    )
    monkeypatch.setattr(service, "MAX_BYTES", 4)
    persist = MagicMock(return_value="a" * 32)
    monkeypatch.setattr(service, "upload", persist)

    async def send():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            path = "/admin/branding/assets/logo"
            valid = await client.post(path, files={"file": ("logo.png", b"four")})
            too_large = await client.post(path, files={"file": ("logo.png", b"five!")})
            extra = await client.post(
                path,
                files=[
                    ("file", ("one.png", b"one")),
                    ("file", ("two.png", b"two")),
                ],
            )
            contract = (await client.get("/openapi.json")).json()["paths"][
                "/admin/branding/assets/{kind}"
            ]["post"]
        return valid, too_large, extra, contract

    valid, too_large, extra, contract = asyncio.run(send())
    assert valid.status_code == 201 and valid.json()["id"] == "a" * 32
    assert too_large.status_code == 413
    assert extra.status_code == 400
    assert persist.call_count == 1 and persist.call_args.args[3] == b"four"
    schema = contract["requestBody"]["content"]["multipart/form-data"]["schema"]
    assert schema["required"] == ["file"]
    assert schema["properties"]["file"]["format"] == "binary"


def test_image_payload_is_bounded_before_spool_writes(database, monkeypatch):
    # The envelope allowance is only for framing, never an extension of the image budget.
    monkeypatch.setitem(
        app.dependency_overrides, get_current_user, lambda: User(id=1, role="admin")
    )
    monkeypatch.setattr(service, "MAX_BYTES", 64)
    files = []
    writes = []

    def track_file(*args, **kwargs):
        file = SpooledTemporaryFile(*args, **kwargs)
        original_write = file.write

        def write(data):
            writes.append(len(data))
            return original_write(data)

        monkeypatch.setattr(file, "write", write)
        files.append(file)
        return file

    monkeypatch.setattr("starlette.formparsers.SpooledTemporaryFile", track_file)

    async def content() -> AsyncIterator[bytes]:
        yield PART + b"a" * 50
        yield b"b" * 65
        pytest.fail("The parser requested more bytes after the file limit")

    async def send():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            return await client.post(
                "/admin/branding/assets/logo",
                headers={"Content-Type": CONTENT_TYPE},
                content=content(),
            )

    response = asyncio.run(send())
    assert response.status_code == 413
    assert len(files) == 1 and files[0].closed
    assert writes and sum(writes) <= service.MAX_BYTES
