"""Taxonomy uploads run outside the event loop and retain their HTTP contracts."""

import asyncio
from collections.abc import Generator
from threading import Event, get_ident
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.database import model_registry  # noqa: F401
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.core.frontend import mount_client
from app.glossaries.model import Glossary
from app.taxonomy import router as taxonomy_router
from app.taxonomy.schemas import TaxonomyImportResult, TaxonomyImportValidationResponse
from app.users.model import User

IMPORT_PATH = "/glossaries/3/taxonomy-import"
UPLOAD = {"file": ("../terms.ttl", b"0123456789abcdef", "text/turtle")}


@pytest.fixture
def route_context(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[FastAPI, MagicMock, MagicMock]:
    # Keep persistence isolated while checking the real FastAPI execution boundary.
    app = FastAPI()
    app.include_router(taxonomy_router.router)
    session = MagicMock()
    loop_thread = get_ident()
    glossary = Glossary(id=3)

    def assert_worker() -> None:
        # Blocking database and import operations must never execute on the event loop.
        assert get_ident() != loop_thread

    def session_scope() -> Generator[MagicMock, None, None]:
        # Session acquisition and cleanup use the synchronous dependency lifecycle.
        assert_worker()
        try:
            yield session
        finally:
            assert_worker()

    def lookup(*_args: object) -> Glossary:
        # Glossary loading is part of the worker-side database workflow.
        assert_worker()
        return glossary

    def authorize(*_args: object) -> None:
        # Authorization may query domain responsibilities and must also stay off-loop.
        assert_worker()

    @app.get("/probe")
    async def probe() -> dict[str, bool]:
        # An unrelated request remains available while an import is blocked.
        return {"available": True}

    app.dependency_overrides[get_db] = session_scope
    app.dependency_overrides[get_current_user] = lambda: User(id=1, role="admin")
    session.rollback.side_effect = assert_worker
    monkeypatch.setattr(taxonomy_router, "get_glossary_or_404", lookup)
    monkeypatch.setattr(taxonomy_router, "require_glossary_access", authorize)
    monkeypatch.setattr(taxonomy_router, "MAX_TAXONOMY_FILE_SIZE", 8)
    imports = MagicMock()
    imports.validate.return_value = TaxonomyImportValidationResponse(
        success=True, glossary_id=3, filename="terms.ttl", summary="Validated"
    )
    imports.import_taxonomy.return_value = TaxonomyImportResult(
        success=True, glossary_id=3
    )
    monkeypatch.setattr(taxonomy_router, "taxonomy_imports", imports)
    return app, session, imports


@pytest.mark.parametrize("prefix", ["", "/api"])
@pytest.mark.parametrize("suffix", ["", "/validate"])
def test_taxonomy_multipart_budget_precedes_parsing(route_context, prefix, suffix):
    # Large form fields count toward the request budget on both upload endpoints.
    app, _session, imports = route_context
    mount_client(app, None)
    with TestClient(app) as client:
        response = client.post(
            f"{prefix}{IMPORT_PATH}{suffix}",
            files=UPLOAD,
            data={"options": " " * 65536},
        )
    assert response.status_code == 413
    imports.validate.assert_not_called()
    imports.import_taxonomy.assert_not_called()


@pytest.mark.parametrize(
    "suffix,method", [("/validate", "validate"), ("", "import_taxonomy")]
)
def test_slow_taxonomy_work_does_not_block_other_requests(
    route_context: tuple[FastAPI, MagicMock, MagicMock], suffix: str, method: str
) -> None:
    # Hold the importer open until a second request proves the event loop can respond.
    app, session, imports = route_context
    operation = getattr(imports, method)
    expected = operation.return_value
    entered, release = Event(), Event()
    loop_thread = get_ident()

    def slow_operation(*_args: object) -> object:
        # A bounded wait keeps a regression from hanging the test process.
        assert get_ident() != loop_thread
        entered.set()
        assert release.wait(timeout=5)
        return expected

    operation.side_effect = slow_operation

    async def exercise() -> None:
        # Both requests share one ASGI event loop; no external server is required.
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            request = asyncio.create_task(
                client.post(
                    f"{IMPORT_PATH}{suffix}",
                    files=UPLOAD,
                    data={
                        "options": '{"skip_archaic_terms":true}',
                        "preview_token": "preview",
                    },
                )
            )
            try:
                started = await asyncio.to_thread(entered.wait, 2)
                if not started:
                    await request
                    pytest.fail("The taxonomy workflow did not reach the worker")
                probe = await asyncio.wait_for(client.get("/probe"), timeout=1)
                assert probe.json() == {"available": True}
            finally:
                release.set()
                response = await request
            assert response.status_code == 200, response.text
            assert response.json()["success"] is True

    asyncio.run(exercise())
    # Uploads retain their bounded read, safe filename, options and preview token.
    args = operation.call_args.args
    assert args[0] is session
    assert args[3:5] == ("terms.ttl", b"012345678")
    assert args[5].skip_archaic_terms is True
    if method == "import_taxonomy":
        assert args[6] == "preview"


@pytest.mark.parametrize("suffix,status", [("/validate", 200), ("", 422)])
def test_missing_taxonomy_file_keeps_existing_response(
    route_context: tuple[FastAPI, MagicMock, MagicMock], suffix: str, status: int
) -> None:
    # A missing upload returns the existing actionable response without invoking import.
    app, _session, imports = route_context
    response = TestClient(app).post(f"{IMPORT_PATH}{suffix}")
    assert response.status_code == status
    assert response.json()["error_code"] == "file_required"
    imports.validate.assert_not_called()
    imports.import_taxonomy.assert_not_called()


@pytest.mark.parametrize("suffix", ["/validate", ""])
@pytest.mark.parametrize("status", [401, 403, 404])
def test_taxonomy_authorization_precedes_import(
    route_context: tuple[FastAPI, MagicMock, MagicMock],
    monkeypatch: pytest.MonkeyPatch,
    suffix: str,
    status: int,
) -> None:
    # Missing sign-in, unreadable glossaries and denied edits must never reach the importer.
    app, _session, imports = route_context
    if status == 401:
        app.dependency_overrides.pop(get_current_user)
    else:

        def deny(*_args: object) -> None:
            # Preserve the existing visibility and permission responses.
            raise HTTPException(status_code=status, detail="Not available")

        operation = (
            "get_glossary_or_404" if status == 404 else "require_glossary_access"
        )
        monkeypatch.setattr(taxonomy_router, operation, deny)
    response = TestClient(app).post(f"{IMPORT_PATH}{suffix}", files=UPLOAD)
    assert response.status_code == status
    imports.validate.assert_not_called()
    imports.import_taxonomy.assert_not_called()


@pytest.mark.parametrize("suffix", ["/validate", ""])
def test_invalid_taxonomy_options_keep_existing_error_handling(
    route_context: tuple[FastAPI, MagicMock, MagicMock], suffix: str
) -> None:
    # Invalid options fail before parsing the taxonomy; import errors also roll back.
    app, session, imports = route_context
    response = TestClient(app).post(
        f"{IMPORT_PATH}{suffix}", files=UPLOAD, data={"options": "invalid-json"}
    )
    assert response.status_code == 422
    if suffix:
        assert response.json() == {"detail": "Invalid taxonomy resolution options."}
        session.rollback.assert_not_called()
    else:
        assert response.json()["error_code"] == "import_failed"
        session.rollback.assert_called_once()
    imports.validate.assert_not_called()
    imports.import_taxonomy.assert_not_called()


@pytest.mark.parametrize(
    "failure", ["exception", "import_conflict", "invalid_taxonomy"]
)
def test_taxonomy_import_failure_responses(
    route_context: tuple[FastAPI, MagicMock, MagicMock], failure: str
) -> None:
    # Worker execution preserves conflict status codes and transaction rollback responses.
    app, session, imports = route_context
    operation = imports.import_taxonomy
    if failure == "exception":
        operation.side_effect = HTTPException(status_code=409, detail="Import rejected")
    else:
        operation.return_value = TaxonomyImportResult(
            success=False, glossary_id=3, error_code=failure
        )
    response = TestClient(app).post(IMPORT_PATH, files=UPLOAD)
    assert response.status_code == (422 if failure == "invalid_taxonomy" else 409)
    assert response.json()["success"] is False
    if failure == "exception":
        assert response.json()["error_code"] == "import_failed"
        session.rollback.assert_called_once()
