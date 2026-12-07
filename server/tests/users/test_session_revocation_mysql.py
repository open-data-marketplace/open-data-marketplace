"""Exercise session isolation, expiry and atomic revocation on PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier, Event
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.database.session import SessionLocal, engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token, hash_password
from app.main import app
from app.users import service
from app.users.model import User
from app.users.schemas import UserUpdate

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


@pytest.fixture
def accounts(request: pytest.FixtureRequest):
    # Own and remove only these accounts; never reset the shared test database.
    role = getattr(request, "param", "guest")
    with SessionLocal() as db:
        users = [
            User(
                username=f"revoke-{uuid4().hex}",
                password=hash_password("before"),
                email="",
                role=role,
            )
            for role in (role, "admin")
        ]
        db.add_all(users)
        db.commit()
        ids = [user.id for user in users]
        names = [user.username for user in users]
    try:
        yield ids, names
    finally:
        with SessionLocal() as db, db.begin():
            db.execute(delete(User).where(User.id.in_(ids)))


def replay(client, cookie):
    # Simulate an attacker retaining a copy independently of the browser cookie jar.
    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE, cookie, domain="testserver.local")
    return client.get("/auth/me")


def test_logout_clears_cookie_for_an_account_that_no_longer_exists():
    # Database rebuilds can remove the account while its signed browser cookie remains.
    client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    client.cookies.set(
        SESSION_COOKIE, create_session_token(2_000_000_000), domain="testserver.local"
    )
    assert client.get("/auth/session").status_code == 401
    response = client.post("/auth/logout")
    assert response.status_code == 204
    assert "Max-Age=0" in response.headers["set-cookie"]
    assert client.get("/auth/session").json() is None


def test_logout_revokes_copies_but_stale_logout_preserves_new_login(accounts):
    # All account cookies expire together, while another account remains signed in.
    ids, names = accounts
    client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    login = client.post(
        "/auth/login", json={"username": names[0], "password": "before"}
    )
    assert login.status_code == 200
    old = client.cookies[SESSION_COOKIE]
    assert replay(client, old).status_code == 200
    assert client.post("/auth/logout").status_code == 204
    assert replay(client, old).status_code == 401
    assert replay(client, create_session_token(ids[1])).status_code == 200
    client.cookies.clear()
    assert (
        client.post(
            "/auth/login", json={"username": names[0], "password": "before"}
        ).status_code
        == 200
    )
    new = client.cookies[SESSION_COOKIE]
    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE, old, domain="testserver.local")
    assert client.post("/auth/logout").status_code == 204
    assert replay(client, new).status_code == 200
    assert client.post("/auth/logout").status_code == 204
    assert replay(client, new).status_code == 401


@pytest.mark.parametrize(
    "accounts", ["guest", "central_data_steward", "admin"], indirect=True
)
@pytest.mark.parametrize("entry,alternate", [("", "/api"), ("/api", "")])
def test_session_and_csrf_across_routes(accounts, entry, alternate, monkeypatch):
    # Exercise browser requests through a path-prefixed HTTPS deployment and both API entries.
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("OIDC_ENABLED", "false")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    origin = "https://marketplace.example"
    gateway = "/gateway"
    first, second = gateway + entry, gateway + alternate
    ids, names = accounts
    with (
        closing(TestClient(app, base_url=origin, root_path=gateway)) as browser,
        closing(TestClient(app, base_url=origin, root_path=gateway)) as other,
    ):
        # A browser's Origin has no path even when every application URL does.
        for client, name in zip((browser, other), names, strict=True):
            login = client.post(
                f"{first}/auth/login",
                headers={"Origin": origin},
                json={"username": name, "password": "before"},
            )
            assert login.status_code == 200
            assert login.headers["cache-control"] == "no-store"
            assert "Secure" in login.headers["set-cookie"]

        original = browser.cookies[SESSION_COOKIE]
        restored = browser.get(f"{second}/auth/session")
        assert restored.json()["id"] == ids[0]
        assert restored.headers["cache-control"] == "no-store"
        # Rejected writes must leave the session live across both entry points.
        for headers in (
            {},
            {"Origin": "https://unrelated.example", "X-Marketplace-CSRF": "1"},
            {"Origin": origin, "Sec-Fetch-Site": "cross-site"},
        ):
            assert (
                browser.post(f"{second}/auth/logout", headers=headers).status_code
                == 403
            )
        current = browser.get(f"{first}/auth/me")
        assert current.json()["id"] == ids[0]
        assert current.headers["cache-control"] == "no-store"

        # Logout through the other route revokes copies, while the other account stays signed in.
        logout = browser.post(
            f"{second}/auth/logout", headers={"Referer": f"{origin}{gateway}/"}
        )
        assert logout.status_code == 204
        assert logout.headers["cache-control"] == "no-store"
        assert "Secure" in logout.headers["set-cookie"]
        assert "Max-Age=0" in logout.headers["set-cookie"]
        assert browser.get(f"{first}/auth/session").json() is None
        browser.cookies.set(SESSION_COOKIE, original, domain="marketplace.example")
        assert browser.get(f"{first}/auth/me").status_code == 401
        assert other.get(f"{second}/auth/me").json()["id"] == ids[1]

        # A signed but expired cookie for an otherwise active account fails on both paths.
        browser.cookies.set(
            SESSION_COOKIE,
            create_session_token(ids[1], now=0),
            domain="marketplace.example",
        )
        for path in (first, second):
            assert browser.get(f"{path}/auth/session").status_code == 401


@pytest.mark.parametrize("admin_reset", [False, True])
def test_password_change_revokes_old_cookies_and_preserves_acting_browser(
    accounts, admin_reset
):
    # Self edits renew only that browser; administrator resets revoke the target account.
    ids, names = accounts
    target_cookie = create_session_token(ids[0])
    actor_cookie = create_session_token(ids[1] if admin_reset else ids[0])
    client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    client.cookies.set(SESSION_COOKIE, actor_cookie, domain="testserver.local")
    response = client.put(
        f"/users/{ids[0]}",
        json={
            "username": names[0],
            "email": "",
            "password": "After-Password9!",
            **({} if admin_reset else {"current_password": "before"}),
        },
    )
    assert response.status_code == 200
    assert "session_version" not in response.json()
    assert client.get("/auth/me").status_code == 200
    if admin_reset:
        assert "set-cookie" not in response.headers
    else:
        assert client.cookies[SESSION_COOKIE] != target_cookie
    assert replay(client, target_cookie).status_code == 401
    client.cookies.clear()
    assert (
        client.post(
            "/auth/login", json={"username": names[0], "password": "before"}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/auth/login", json={"username": names[0], "password": "After-Password9!"}
        ).status_code
        == 200
    )


def test_conflicting_password_update_rolls_back_revocation(accounts):
    # A rejected profile edit cannot silently change either password or cookie validity.
    ids, names = accounts
    with SessionLocal() as db:
        user = db.get(User, ids[0])
        assert user is not None
        with pytest.raises(HTTPException) as error:
            service.update_user(
                ids[0],
                UserUpdate(
                    username=names[1],
                    email="",
                    password="After-Password9!",
                    current_password="before",
                ),
                db,
                user,
            )
        assert getattr(error.value, "status_code", None) == 409
        db.refresh(user)
        assert user.session_version == 0
    client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    assert replay(client, create_session_token(ids[0])).status_code == 200
    client.cookies.clear()
    assert (
        client.post(
            "/auth/login", json={"username": names[0], "password": "before"}
        ).status_code
        == 200
    )


def test_concurrent_password_change_and_logout_cannot_lose_revocation(accounts):
    # Both operations may read the same generation before contending for the account row.
    ids, names = accounts
    barrier = Barrier(2)
    logged_out = Event()

    def password_change():
        # Load the original generation before the competing logout starts.
        with SessionLocal() as db:
            user = db.get(User, ids[0])
            assert user is not None
            barrier.wait(timeout=5)
            assert logged_out.wait(timeout=5)
            service.update_user(
                ids[0],
                UserUpdate(
                    username=names[0],
                    email="",
                    password="After-Password9!",
                    current_password="before",
                ),
                db,
                user,
            )

    def logout():
        # The conditional update either advances the original epoch or observes its revocation.
        with SessionLocal() as db:
            barrier.wait(timeout=5)
            service.revoke_sessions(create_session_token(ids[0]), db)
            logged_out.set()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(password_change), pool.submit(logout)]
        for future in futures:
            future.result(timeout=10)
    with SessionLocal() as db:
        user = db.get(User, ids[0])
        assert user is not None and user.session_version == 2
    client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    assert replay(client, create_session_token(ids[0])).status_code == 401


@pytest.mark.parametrize("prefix", ["", "/api"])
def test_stolen_session_cannot_replace_persisted_credentials(accounts, prefix):
    # Both API entries must leave the account and its sessions intact when proof fails.
    ids, names = accounts
    with TestClient(app, headers={"X-Marketplace-CSRF": "1"}) as client:
        client.cookies.set(SESSION_COOKIE, create_session_token(ids[0]))
        for proof in (None, "incorrect"):
            response = client.put(
                f"{prefix}/users/{ids[0]}",
                json={
                    "username": names[0] + "-changed",
                    "email": "changed@example.test",
                    "password": "After-Password9!",
                    "current_password": proof,
                },
            )
            assert response.status_code == 403
            assert "set-cookie" not in response.headers
        assert client.get("/auth/me").json()["username"] == names[0]
    with SessionLocal() as db:
        user = db.get_one(User, ids[0])
        assert user.username == names[0] and user.email == ""
        assert user.session_version == 0


def test_competing_password_changes_recheck_the_locked_credential(accounts):
    # Two requests with the original password cannot both succeed after one replaces it.
    ids, names = accounts
    barrier = Barrier(2)

    def replace_password():
        # Both sessions load the old credential before either request obtains its change lock.
        with SessionLocal() as db:
            user = db.get_one(User, ids[0])
            barrier.wait(timeout=5)
            try:
                service.update_user(
                    ids[0],
                    UserUpdate(
                        username=names[0],
                        email="",
                        password="After-Password9!",
                        current_password="before",
                    ),
                    db,
                    user,
                )
                return 200
            except HTTPException as error:
                return error.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(replace_password) for _ in range(2)]
        assert sorted(future.result(timeout=10) for future in futures) == [200, 403]
    with SessionLocal() as db:
        assert db.get_one(User, ids[0]).session_version == 1
