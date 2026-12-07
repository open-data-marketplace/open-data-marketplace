"""Configuration and durable reset history use isolated PostgreSQL catalogues."""

from contextlib import nullcontext
from unittest.mock import MagicMock

import pytest
from alembic import command
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session

from app.audit.model import AuditRecord
from app.audit.service import set_audit_actor
from app.authorization.capabilities import effective_capabilities
from app.core.database.session import get_db
from app.core.dependencies import SESSION_COOKIE, get_current_user
from app.core.security import create_session_token
from app.domains.feature_scope import (
    DomainFeatureScope,
    DomainFeatureScopeChange,
    DomainFeatureScopeUpdate,
    ExperienceScopesUpdate,
    FeatureScopeValues,
    read_experience_scopes,
    read_feature_scopes,
    update_experience_scopes,
    update_feature_scopes,
)
from app.domains.model import Domain
from app.main import app
from app.users.model import User


@pytest.fixture
def configured(migration_catalogue):
    # Each test owns a migrated schema rather than changing development catalogue data.
    engine, _ = migration_catalogue
    with Session(engine, expire_on_commit=False) as db:
        admin = User(
            username="scope-admin",
            email="scope@example.test",
            password="fixture",
            role="admin",
        )
        db.add(admin)
        db.flush()
        set_audit_actor(db, admin)
        parent = Domain(name="Finance", description="", functional_owner_id=admin.id)
        db.add(parent)
        db.flush()
        db.add(
            Domain(
                name="Finance analytics",
                description="",
                functional_owner_id=admin.id,
                parent_domain_id=parent.id,
            )
        )
        db.commit()
        yield db, admin, parent


def change(row, **overrides):
    # Edits carry the same effective snapshot token provided to the settings UI.
    return DomainFeatureScopeChange(
        domain_id=row.domain_id,
        version=row.version,
        settings=row.settings.model_copy(update=overrides),
    )


def test_defaults_customization_reset_and_history(configured):
    # No rows means enabled; a parent restriction leaves its child unchanged.
    db, admin, parent = configured
    rows = read_feature_scopes(db, admin)
    assert len(rows) == 2 and all(not row.customized for row in rows)
    assert db.scalars(select(DomainFeatureScope)).all() == []
    updated = update_feature_scopes(
        db,
        admin,
        DomainFeatureScopeUpdate(
            changes=[change(rows[0], quality_remediation_enabled=False)]
        ),
    )
    assert updated[0].customized and not updated[0].settings.quality_remediation_enabled
    assert all(updated[1].settings.model_dump().values())
    scope = db.get(DomainFeatureScope, parent.id)
    assert (
        scope
        and scope.updated_by_user_id == admin.id
        and scope.created_at
        and scope.updated_at
    )
    # Reset removes the override, but the effective false-to-true transition survives in audit history.
    reset = update_feature_scopes(
        db,
        admin,
        DomainFeatureScopeUpdate(
            changes=[change(updated[0], quality_remediation_enabled=True)]
        ),
    )
    assert not reset[0].customized and db.get(DomainFeatureScope, parent.id) is None
    events = db.scalars(
        select(AuditRecord)
        .where(AuditRecord.object_type == "domain_feature_scope")
        .order_by(AuditRecord.id)
    ).all()
    assert len(events) == 2
    for event, before, after in [(events[0], True, False), (events[1], False, True)]:
        assert event.changes["quality_remediation_enabled"]["before"]["value"] is before
        assert event.changes["quality_remediation_enabled"]["after"]["value"] is after
        assert event.subject_id == str(parent.id)
    assert "defaults" in events[1].description
    update_feature_scopes(
        db, admin, DomainFeatureScopeUpdate(changes=[change(reset[0])])
    )
    assert (
        len(
            db.scalars(
                select(AuditRecord).where(
                    AuditRecord.object_type == "domain_feature_scope"
                )
            ).all()
        )
        == 2
    )


def test_stale_bulk_save_is_atomic(configured):
    # Another administrator's change rejects the entire stale submission, including unrelated valid rows.
    db, admin, _ = configured
    rows = read_feature_scopes(db, admin)
    update_feature_scopes(
        db,
        admin,
        DomainFeatureScopeUpdate(
            changes=[change(rows[1], glossary_business_terms_enabled=False)]
        ),
    )
    with pytest.raises(HTTPException) as error:
        update_feature_scopes(
            db,
            admin,
            DomainFeatureScopeUpdate(
                changes=[
                    change(rows[0], quality_remediation_enabled=False),
                    change(rows[1], quality_remediation_enabled=False),
                ]
            ),
        )
    assert error.value.status_code == 409
    assert read_feature_scopes(db, admin)[0].settings.quality_remediation_enabled
    with pytest.raises(HTTPException) as missing:
        update_feature_scopes(
            db,
            admin,
            DomainFeatureScopeUpdate(
                changes=[
                    DomainFeatureScopeChange(
                        domain_id=999999,
                        version="0" * 64,
                        settings=FeatureScopeValues(),
                    )
                ]
            ),
        )
    assert missing.value.status_code == 404


def test_audit_failure_rolls_back(configured, monkeypatch):
    # Settings cannot commit without their durable receipt.
    db, admin, _ = configured
    row = read_feature_scopes(db, admin)[0]

    def fail(*args, **kwargs):
        # Model an unavailable central audit writer.
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr("app.domains.feature_scope.write_audit_event", fail)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        update_feature_scopes(
            db,
            admin,
            DomainFeatureScopeUpdate(
                changes=[change(row, quality_remediation_enabled=False)]
            ),
        )
    assert db.scalars(select(DomainFeatureScope)).all() == []


def test_http_authorization_and_validation(configured):
    # Admin browser sessions can read/write; guests and anonymous visitors cannot use either endpoint.
    db, admin, _ = configured
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        client = TestClient(app)
        response = client.get("/admin/domain-feature-scopes")
        assert (
            response.status_code == 200
            and response.headers["cache-control"] == "no-store"
        )
        row = response.json()[0]
        payload = {
            "changes": [
                {
                    "domain_id": row["domain_id"],
                    "version": row["version"],
                    "settings": {
                        **row["settings"],
                        "glossary_business_terms_enabled": False,
                    },
                }
            ]
        }
        assert (
            client.put("/admin/domain-feature-scopes", json=payload).status_code == 200
        )
        app.dependency_overrides[get_current_user] = lambda: User(id=99, role="guest")
        assert client.get("/admin/domain-feature-scopes").status_code == 403
        assert (
            client.put("/admin/domain-feature-scopes", json=payload).status_code == 403
        )
        del app.dependency_overrides[get_current_user]
        assert client.get("/admin/domain-feature-scopes").status_code == 401
        assert (
            client.put("/admin/domain-feature-scopes", json=payload).status_code == 401
        )
    finally:
        app.dependency_overrides.clear()
    # Invalid checkbox shapes, unknown keys and duplicate domain instructions fail validation.
    for invalid in [{"quality_remediation_enabled": "false"}, {"unknown": False}]:
        with pytest.raises(ValidationError):
            FeatureScopeValues.model_validate(invalid)
    item = change(read_feature_scopes(db, admin)[0])
    with pytest.raises(ValidationError):
        DomainFeatureScopeUpdate(changes=[item, item])
    guest_db = MagicMock()
    with pytest.raises(HTTPException):
        read_feature_scopes(guest_db, User(role="guest"))
    guest_db.execute.assert_not_called()


def test_migration_round_trip(migration_catalogue):
    # The complete fresh baseline restores sparse, default-enabled configuration.
    engine, config = migration_catalogue
    columns = inspect(engine).get_columns("domain_feature_scope")
    assert [column["name"] for column in columns][-2:] == ["created_at", "updated_at"]
    # A configured application experience is retained business data.
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE application_feature_scope SET glossary_business_terms_enabled = false"
            )
        )
    with pytest.raises(
        RuntimeError, match="application_feature_scope contains business data"
    ):
        command.downgrade(config, "base")
    with engine.begin() as connection:
        assert (
            connection.scalar(
                text(
                    "SELECT glossary_business_terms_enabled FROM application_feature_scope"
                )
            )
            is False
        )
        connection.execute(
            text(
                "UPDATE application_feature_scope SET glossary_business_terms_enabled = true"
            )
        )
    command.downgrade(config, "base")
    assert "domain_feature_scope" not in inspect(engine).get_table_names()
    command.upgrade(config, "head")
    assert "domain_feature_scope" in inspect(engine).get_table_names()
    with engine.connect() as connection:
        assert connection.execute(
            text("""
                SELECT id, catalogue_foundation_enabled, quality_remediation_enabled,
                       business_logical_modelling_enabled, delivery_consumption_enabled,
                       glossary_business_terms_enabled FROM application_feature_scope
            """)
        ).one() == (1, True, True, True, True, True)


def test_application_override_is_atomic_and_restores_domain_choices(configured):
    # A stale domain token must cancel the application edit as well.
    db, admin, parent = configured
    initial = read_experience_scopes(db, admin)
    toggle = initial.application.model_copy(
        update={"settings": FeatureScopeValues(quality_remediation_enabled=False)}
    )
    domain_edit = change(initial.domains[0], quality_remediation_enabled=False)
    with pytest.raises(HTTPException, match="Reload"):
        update_experience_scopes(
            db,
            admin,
            ExperienceScopesUpdate(
                application=toggle,
                changes=[domain_edit.model_copy(update={"version": "0" * 64})],
            ),
        )
    assert read_experience_scopes(db, admin) == initial
    disabled = update_experience_scopes(
        db, admin, ExperienceScopesUpdate(application=toggle, changes=[domain_edit])
    )
    assert not effective_capabilities(
        db, admin, "data_issue", domain_id=disabled.domains[1].domain_id
    ).create
    restored = update_experience_scopes(
        db,
        admin,
        ExperienceScopesUpdate(
            application=disabled.application.model_copy(
                update={"settings": FeatureScopeValues()}
            )
        ),
    )
    assert restored.domains == disabled.domains
    assert not effective_capabilities(
        db, admin, "data_issue", domain_id=parent.id
    ).create
    assert effective_capabilities(
        db, admin, "data_issue", domain_id=restored.domains[1].domain_id
    ).create


def test_disabled_experiences_deny_guest_routes_and_hide_search(
    configured, monkeypatch
):
    # Both anonymous public visitors and signed-in Guests can bypass the navbar with an HTTP request.
    db, admin, parent = configured
    guest = User(
        username="scope-guest",
        email="guest@example.test",
        password="fixture",
        role="guest",
    )
    db.add(guest)
    db.commit()
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    # The experience gate owns its short read session independently of route dependencies.
    monkeypatch.setattr(
        "app.authorization.experience_access.SessionLocal", lambda: nullcontext(db)
    )
    updated = read_experience_scopes(db, admin).application.model_copy(
        update={
            "settings": FeatureScopeValues(
                quality_remediation_enabled=False, catalogue_foundation_enabled=False
            )
        }
    )
    update_experience_scopes(db, admin, ExperienceScopesUpdate(application=updated))
    client = TestClient(app)
    assert (
        client.get("/api/config/public").json()["experiences"][
            "quality_remediation_enabled"
        ]
        is False
    )
    assert client.get("/api/public/data-quality/overview").status_code == 404
    assert client.get("/markdown/data-quality-checks/index.md").status_code == 404
    assert client.get(f"/api/public/domains/{parent.id}").status_code == 404
    assert (
        client.get("/api/public/search", params={"q": "Finance"}).json()["counts"][
            "domains"
        ]
        == 0
    )
    products = client.get("/api/public/data-products/discovery")
    assert products.status_code == 200 and products.json()["quality_counts"] is None
    current = read_experience_scopes(db, admin).application
    update_experience_scopes(
        db,
        admin,
        ExperienceScopesUpdate(
            application=current.model_copy(
                update={
                    "settings": FeatureScopeValues(
                        **dict.fromkeys(FeatureScopeValues.model_fields, False)
                    )
                }
            )
        ),
    )
    for path in (
        "/api/public/glossaries",
        "/api/public/data-products",
        "/api/public/critical-data-elements",
    ):
        assert client.get(path).status_code == 404
    client.cookies.set(
        SESSION_COOKIE,
        create_session_token(guest.id, session_version=guest.session_version),
    )
    for path in (
        "/api/domains",
        "/api/public/data-quality/overview",
        "/api/business-rules",
    ):
        assert client.get(path).status_code == 404
    assert client.get("/api/admin/experience-scopes").status_code == 403
