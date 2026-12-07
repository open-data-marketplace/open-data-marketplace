from pathlib import Path

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.core.config import client_dist_directory
from app.core.frontend import mount_client
from app.main import app as marketplace


@pytest.fixture
def build(tmp_path: Path) -> Path:
    # A small build exercises delivery without rebuilding the client in unit tests.
    (tmp_path / "index.html").write_text('<script src="/static/app.js"></script>')
    (tmp_path / "static").mkdir()
    (tmp_path / "static" / "app.js").write_text("console.log('marketplace')")
    (tmp_path / "favicon.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    return tmp_path


@pytest.fixture
def client(build: Path) -> TestClient:
    # Mirror existing unprefixed APIs and verify aliases share their dependencies.
    app = FastAPI()

    def current_user() -> str:
        # Both entry points must enforce the same sign-in requirement.
        raise HTTPException(status_code=401, detail="Sign in required")

    @app.get("/assets/{asset_id}")
    def asset(asset_id: int, user: str = Depends(current_user)) -> dict[str, object]:
        # Keep the legacy Assets API separate from built client files.
        return {"id": asset_id, "user": user}

    mount_client(app, build)
    return TestClient(app)


def test_serves_index_and_root_public_files(client: TestClient) -> None:
    # The entry page and public files are available from the API origin.
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "/static/app.js" in response.text
    assert response.headers["cache-control"] == "no-cache"
    assert client.get("/favicon.svg").status_code == 200
    assert client.get("/#domains/1").text == response.text


def test_serves_javascript_with_revalidation_and_head(client: TestClient) -> None:
    # Browsers get JavaScript with validators and can check it without a body.
    response = client.get("/static/app.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    assert response.text == "console.log('marketplace')"
    assert client.head("/static/app.js").content == b""
    cached = client.get(
        "/static/app.js", headers={"If-None-Match": response.headers["etag"]}
    )
    assert cached.status_code == 304
    assert cached.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/assets/1", "/api/assets/1"])
def test_api_authorization_and_overrides_are_preserved(
    client: TestClient, path: str
) -> None:
    # Serving files must not weaken authorization or isolate dependency overrides.
    assert client.get(path).status_code == 401
    app = client.app
    assert isinstance(app, FastAPI)
    route = next(
        route
        for route in app.routes
        if isinstance(route, APIRoute) and route.path == "/assets/{asset_id}"
    )
    dependency = route.dependant.dependencies[0].call
    assert dependency is not None
    app.dependency_overrides[dependency] = lambda: "signed-in"
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() == {"id": 1, "user": "signed-in"}


@pytest.mark.parametrize(
    "path", ["/api/missing", "/static/missing.js", "/missing", "/api/static/app.js"]
)
def test_missing_resources_are_not_html(client: TestClient, path: str) -> None:
    # Missing API routes and files must not masquerade as a successful app page.
    response = client.get(path)
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")


def test_static_files_are_read_only_and_confined(
    client: TestClient, build: Path
) -> None:
    # Only build files may be read, never sibling configuration or symlink targets.
    secret = build.parent / "private.txt"
    secret.write_text("private")
    (build / "leaked.txt").symlink_to(secret)
    for path in ["/%2e%2e/private.txt", "/leaked.txt"]:
        assert client.get(path).status_code == 404
    assert client.post("/static/app.js").status_code == 405


def test_api_only_development_remains_available() -> None:
    # A checkout without a client build can still expose API documentation.
    app = FastAPI()
    mount_client(app, None)
    client = TestClient(app)
    assert client.get("/").status_code == 404
    assert client.get("/api/openapi.json").status_code == 200
    assert client.get("/docs").status_code == 200


def test_explicit_build_path_is_validated(
    monkeypatch: pytest.MonkeyPatch, build: Path
) -> None:
    # Packaging mistakes fail early when a deployment explicitly requires a build.
    monkeypatch.setenv("CLIENT_DIST_DIR", str(build))
    assert client_dist_directory() == build
    (build / "index.html").unlink()
    with pytest.raises(RuntimeError, match="missing index.html"):
        client_dist_directory()
    monkeypatch.setenv("CLIENT_DIST_DIR", str(build / "missing"))
    with pytest.raises(RuntimeError, match="missing index.html"):
        client_dist_directory()


@pytest.mark.parametrize("path", ["/auth/me", "/api/auth/me"])
def test_marketplace_keeps_authentication_on_both_api_paths(path: str) -> None:
    # Exercise the assembled application without requiring a database or lifespan.
    response = TestClient(marketplace).get(path)
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/json")
