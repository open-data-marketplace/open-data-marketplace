"""Code availability supports form validation while API/database uniqueness remains authoritative."""

from uuid import uuid4

from sqlalchemy import delete

from app.core.database.session import SessionLocal
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.model import SourceSystem
from app.users.model import User
from tests.source_systems.test_source_setup_catalogs_mysql import (
    configured as configured,  # noqa: F401
)
from tests.source_systems.test_source_setup_catalogs_mysql import (
    pytestmark as pytestmark,
)
from tests.source_systems.test_source_setup_catalogs_mysql import (
    scan_context as scan_context,  # noqa: F401
)


def test_code_check_is_global_exact_and_accepts_the_sources_own_code(configured):
    # Inactive platforms still reserve their identity; a similarly prefixed code is independent.
    client, context, _ = configured
    with SessionLocal() as db, db.begin():
        db.get_one(SourceSystem, context.source_id).is_active = False
    endpoint = "/source-systems/code-availability"
    response = client.get(endpoint, params={"code": context.code})
    assert response.status_code == 200
    assert response.json() == {"code": context.code, "available": False}
    assert (
        client.get(
            endpoint, params={"code": context.code, "system_id": context.source_id}
        ).json()["available"]
        is True
    )
    assert (
        client.get(endpoint, params={"code": context.code + "_different"}).json()[
            "available"
        ]
        is True
    )
    assert client.get(endpoint, params={"code": "Invalid code"}).status_code == 422


def test_duplicate_create_and_setup_are_rejected_even_after_an_availability_check(
    configured,
):
    # Save-time validation remains necessary because another user can reserve a code after the check.
    client, context, _ = configured
    collision = "code_check_" + uuid4().hex[:12]
    assert (
        client.get(
            "/source-systems/code-availability", params={"code": collision}
        ).json()["available"]
        is True
    )
    with SessionLocal() as db, db.begin():
        other = SourceSystem(code=collision, name=collision, source_type="mysql")
        db.add(other)
        db.flush()
        other_id = other.id
    try:
        payload = {
            "code": collision,
            "name": context.code + "_new",
            "source_type": "mysql",
        }
        response = client.post("/source-systems", json=payload)
        assert (
            response.status_code == 409
            and response.json()["detail"] == "Source system code already exists"
        )
        run_id = context.enqueue()
        response = client.put(
            f"/source-systems/{context.source_id}/setup",
            json={"source": {"code": collision}},
        )
        assert response.status_code == 409
        # A duplicate configuration must roll back the attempted job cancellation too.
        from app.source_systems.model import SourceSystemSyncRun

        with SessionLocal() as db:
            assert db.get_one(SourceSystemSyncRun, run_id).status == "queued"
            assert db.get_one(SourceSystem, context.source_id).code == context.code
    finally:
        with SessionLocal() as db, db.begin():
            db.execute(delete(SourceSystem).where(SourceSystem.id == other_id))


def test_unprivileged_users_cannot_probe_codes_or_exclude_guessed_sources(configured):
    # The endpoint reveals only a boolean to authorized source managers, never other source details.
    client, context, actor_id = configured
    app.dependency_overrides[get_current_user] = lambda: User(id=actor_id, role="guest")
    for params in (
        {"code": context.code},
        {"code": context.code, "system_id": context.source_id},
    ):
        assert (
            client.get("/source-systems/code-availability", params=params).status_code
            == 403
        )
