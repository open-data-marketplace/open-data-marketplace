"""Run the normal ODM application and credential lifecycle for each HTTP workflow."""

import os
import socket
from collections.abc import Iterator
from secrets import token_urlsafe
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4

import httpx
import pytest
import uvicorn
from sqlalchemy.orm import Session, sessionmaker

from app.core.database.session import engine
from app.core.security import hash_password
from app.domains.model import Domain
from app.external_applications.permission_catalogue import AVAILABLE_PERMISSIONS
from app.main import app
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.external_applications.http_contract.support import (
    ApplicationHTTP,
    Credential,
    status,
)


@pytest.fixture
def api_database(mysql_catalogue) -> sessionmaker[Session]:
    # The normal application session factory is routed to Alembic's disposable test schema.
    assert engine.url.host in {"localhost", "127.0.0.1", "::1"}
    return sessionmaker(mysql_catalogue[0], expire_on_commit=False)


@pytest.fixture
def api_url(api_database, monkeypatch, tmp_path) -> Iterator[str]:
    # Run the actual lifespan and middleware, with the shared test fixtures disabling background jobs.
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("OIDC_ENABLED", "false")
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "false")
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", "local")
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_DIRECTORY", str(tmp_path / "evidence"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{listener.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_config=None))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 20
            while not server.started and thread.is_alive() and monotonic() < deadline:
                sleep(0.02)
            assert server.started, "ODM did not start on the isolated HTTP listener"
            yield base
        finally:
            server.should_exit = True
            thread.join(20)
            assert not thread.is_alive(), "ODM did not stop its isolated HTTP listener"


@pytest.fixture
def api_owner(api_database):
    # A fixture administrator signs in normally and owns the two test domains.
    password = token_urlsafe(24)
    identity = uuid4().hex[:12]
    with api_database.begin() as db:
        owner = User(
            username=f"api-{identity}",
            password=hash_password(password),
            email=f"{identity}@example.test",
            role="admin",
        )
        db.add(owner)
        db.flush()
        own = Domain(
            name=f"HTTP catalogue {identity}",
            description="HTTP test",
            functional_owner_id=owner.id,
        )
        foreign = Domain(
            name=f"HTTP foreign {identity}",
            description="Outside application scope",
            functional_owner_id=owner.id,
        )
        db.add_all([own, foreign])
        db.flush()
        db.add(
            UserDomainResponsibility(
                user_id=owner.id, domain_id=own.id, role="data_domain_owner"
            )
        )
    return owner, password, own, foreign


def register(admin, domain_id, permissions, *, enabled=True) -> Credential:
    # Register first, issue a separate credential, and never write its secret to the test report.
    response = admin.post(
        "/admin/external-applications",
        json={
            "name": f"HTTP application {uuid4().hex[:12]}",
            "description": "Isolated External Application API verification",
            "domain_id": domain_id,
            "enabled": enabled,
            "api_permissions": sorted(permissions),
        },
    )
    status(response, 201)
    application_id = response.json()["id"]
    response = admin.post(
        f"/admin/external-applications/{application_id}/tokens",
        json={"expires_at": None},
    )
    status(response, 201)
    assert response.headers["cache-control"] == "no-store"
    credential = response.json()
    return Credential(application_id, credential["id"], credential["token"])


@pytest.fixture
def http_api(api_url, api_owner, record_property):
    # Administrators only establish the fixture and its credential lifecycle.
    owner, password, own, foreign = api_owner
    options = {"base_url": api_url, "timeout": 25, "trust_env": False}
    with (
        httpx.Client(**options, headers={"X-Marketplace-CSRF": "1"}) as admin,
        httpx.Client(**options) as application,
    ):
        status(
            admin.post(
                "/auth/login", json={"username": owner.username, "password": password}
            ),
            200,
        )
        all_codes = set(AVAILABLE_PERMISSIONS)
        read_codes = {
            code
            for code, permission in AVAILABLE_PERMISSIONS.items()
            if permission.action == "read"
        }
        credentials = {
            "all": register(admin, own.id, all_codes),
            "none": register(admin, own.id, set()),
            "disabled": register(admin, own.id, all_codes),
            "expired": register(admin, own.id, all_codes),
            "revoked": register(admin, own.id, all_codes),
            "foreign": register(admin, foreign.id, all_codes),
            "read_only": register(admin, own.id, read_codes),
            "asset_reader": register(admin, own.id, {"asset_read"}),
        }
        disabled = credentials["disabled"]
        status(
            admin.put(
                f"/admin/external-applications/{disabled.application_id}",
                json={
                    "name": "Disabled HTTP application",
                    "description": "Fixture",
                    "domain_id": own.id,
                    "enabled": False,
                    "api_permissions": sorted(all_codes),
                },
            ),
            200,
        )
        for state in ("expired", "revoked"):
            credential = credentials[state]
            path = f"/admin/external-applications/{credential.application_id}/tokens/{credential.token_id}"
            if state == "expired":
                status(admin.post(path + "/expire"), 200)
            else:
                status(admin.delete(path), 204)
        schema = application.get("/openapi.json")
        status(schema, 200)
        prefix = os.environ.get("ODM_HTTP_API_PREFIX", "")
        assert prefix in {"", "/api"}
        yield ApplicationHTTP(
            application,
            admin,
            schema.json(),
            credentials,
            read_codes,
            record_property,
            prefix,
        )
