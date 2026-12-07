"""Durable human change history is tested on isolated PostgreSQL, never SQLite."""

from uuid import uuid4

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app.activity.model import MarketplaceActivity
from app.audit.model import AuditRecord
from app.audit.service import set_audit_actor
from app.core.database.session import SessionLocal, engine
from app.domains.model import Domain
from app.external_agents import service as token_service
from app.external_agents.model import ExternalAgent, ExternalAgentToken
from app.external_agents.schemas import ExternalAgentTokenCreate
from app.users import service as users
from app.users.model import User
from app.users.schemas import DBModel, RegisterRequest

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


@pytest.fixture
def world(committed_catalogue):
    # Keep retained receipts separate from other modules' synthetic actor IDs.
    # Start with an unattributed fixture; cleanup is privileged test maintenance only.
    key = uuid4().hex
    with SessionLocal() as db:
        actor = User(
            username=f"audit-{key}",
            email="audit@example.test",
            password="unused",
            role="admin",
        )
        db.add(actor)
        db.commit()
        ids = [actor.id]
        try:
            yield db, actor, ids
        finally:
            db.rollback()
            db.info.clear()
            db.execute(
                delete(ExternalAgentToken).where(
                    ExternalAgentToken.created_by_id.in_(ids)
                )
            )
            db.execute(
                delete(ExternalAgent).where(ExternalAgent.created_by_id.in_(ids))
            )
            db.execute(
                delete(MarketplaceActivity).where(MarketplaceActivity.user_id.in_(ids))
            )
            db.execute(delete(Domain).where(Domain.functional_owner_id.in_(ids)))
            db.execute(delete(User).where(User.id.in_(ids)))
            db.commit()
            with engine.begin() as connection:
                connection.execute(
                    AuditRecord.__table__.delete().where(AuditRecord.user_id.in_(ids))
                )


def records(db, actor):
    # Select one caller's receipts so tests can share an isolated migrated database.
    return list(
        db.scalars(
            select(AuditRecord)
            .where(AuditRecord.user_id == actor.id)
            .order_by(AuditRecord.id)
        )
    )


def test_service_creates_and_deletes_keep_attribution_without_content(world):
    # Actual account administration writes receipts and preserves them after actor removal.
    db, actor, ids = world
    target = users.create_user(
        DBModel(
            username=f"target-{uuid4().hex}",
            email="private@example.test",
            password="Audit-Secret-42!",
        ),
        db,
        actor,
    )
    ids.append(target.id)
    receipt = records(db, actor)[0]
    assert receipt.operation == "create" and receipt.object_type == "users"
    assert receipt.object_id == str(target.id) and receipt.timestamp
    assert "password" in receipt.description
    assert "Audit-Secret-42!" not in receipt.description
    assert "private@example.test" not in receipt.description
    target_id = target.id
    users.delete_user(target_id, db, actor)
    assert [(row.operation, row.object_id) for row in records(db, actor)] == [
        ("create", str(target_id)),
        ("delete", str(target_id)),
    ]
    db.info.clear()
    db.delete(actor)
    db.commit()
    assert records(db, actor)[0].user_id == actor.id


def test_orm_update_noop_read_and_rollback(world):
    # Only committed changes produce receipts; failed and rolled-back writes leave no history.
    db, actor, _ = world
    set_audit_actor(db, actor)
    actor.role = "guest"
    db.commit()
    first = records(db, actor)
    assert len(first) == 1 and first[0].operation == "update"
    assert "role" in first[0].description
    actor.role = "guest"
    db.commit()
    db.get(User, actor.id)
    assert len(records(db, actor)) == 1
    actor.email = "rolled-back@example.test"
    db.flush()
    db.rollback()
    assert len(records(db, actor)) == 1
    db.add(
        User(
            username=actor.username,
            email="duplicate@example.test",
            password="never-log",
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    assert len(records(db, actor)) == 1


def test_bulk_mutations_record_only_matching_objects(world):
    # Bulk cleanup cannot bypass audit history, and missing targets create no receipts.
    db, actor, ids = world
    target = User(
        username=f"bulk-{uuid4().hex}", email="bulk@example.test", password="secret"
    )
    db.add(target)
    db.commit()
    ids.append(target.id)
    set_audit_actor(db, actor)
    db.execute(update(User).where(User.id == target.id).values(role="admin"))
    db.commit()
    db.execute(delete(User).where(User.id == target.id))
    db.commit()
    db.execute(delete(User).where(User.id == target.id))
    db.commit()
    assert [row.operation for row in records(db, actor)] == ["update", "delete"]
    assert all(row.object_id == str(target.id) for row in records(db, actor))
    # Bulk deletion retains identity and authority evidence while redacting credential material.
    deletion = records(db, actor)[-1]
    assert deletion.changes is not None
    assert deletion.changes["role"] == {
        "before": {"present": True, "type": "string", "value": "admin"},
        "after": {"present": False, "reason": "missing"},
    }
    assert deletion.changes["password"] == {"changed": True, "value_policy": "redacted"}
    assert "secret" not in str(deletion.changes)


def test_view_activity_is_not_audit_history(world):
    # A page view may persist personal activity but must never audit a read.
    db, actor, _ = world
    set_audit_actor(db, actor)
    db.add(
        MarketplaceActivity(
            user_id=actor.id, entity_type="domain", entity_id=1, event_type="view"
        )
    )
    db.commit()
    assert records(db, actor) == []


def test_audit_history_is_append_only(world):
    # Both ORM edits and bulk deletion are rejected, including without actor context.
    db, actor, _ = world
    set_audit_actor(db, actor)
    actor.firstname = "Changed"
    db.commit()
    receipt = records(db, actor)[0]
    db.info.clear()
    receipt.description = "Tampered"
    with pytest.raises(ValueError, match="cannot be updated or deleted"):
        db.flush()
    db.rollback()
    with pytest.raises(ValueError, match="cannot be updated or deleted"):
        db.execute(delete(AuditRecord))
    assert records(db, actor)[0].description != "Tampered"


def test_self_registration_uses_generated_user_identity(world):
    # A new account receives its own actor ID without an existing browser session.
    db, _, ids = world
    registered = users.register(
        RegisterRequest(
            username=f"self-{uuid4().hex}",
            email="self@example.test",
            password="Audit-Private-42!",
            password_confirmation="Audit-Private-42!",
            firstname="Self",
            lastname="Registration",
        ),
        db,
    )
    ids.append(registered.id)
    receipt = records(db, registered)[0]
    assert receipt.user_id == registered.id
    assert receipt.object_id == str(registered.id)
    assert "Audit-Private-42!" not in receipt.description


def test_credential_lifecycle_logs_objects_but_no_bearer_or_hash(world):
    # Issuance, revocation and removal preserve credential attribution without storing secrets.
    db, actor, _ = world
    domain = Domain(
        name=f"audit-domain-{uuid4().hex}",
        description="Test",
        functional_owner_id=actor.id,
    )
    db.add(domain)
    db.commit()
    record, secret = token_service.create_token(
        db,
        actor,
        ExternalAgentTokenCreate(
            name="Audit test", description="private description", domain_id=domain.id
        ),
    )
    token_service.revoke_token(db, actor, record.id)
    token_service.delete_token(db, actor, record.id)
    receipts = records(db, actor)
    token_receipts = [
        row for row in receipts if row.object_type == "external_agent_token"
    ]
    assert [row.operation for row in token_receipts] == ["create", "update", "delete"]
    assert all(
        secret not in row.description
        and record.token_hash not in row.description
        and "private description" not in row.description
        for row in receipts
    )


def test_conversation_clear_all_audits_each_identity_without_content(world):
    # Separate conversation transactions retain attribution and clear every matching chat.
    from app.agent import conversations

    db, actor, _ = world
    first, second = conversations.create(actor.id), conversations.create(actor.id)
    conversations.read(first.id, actor.id)
    assert len(records(db, actor)) == 2
    conversations.remove_all(actor.id)
    # Refresh MySQL's repeatable-read snapshot after the separate session commits.
    db.rollback()
    receipts = records(db, actor)
    assert [row.operation for row in receipts] == [
        "create",
        "create",
        "delete",
        "delete",
    ]
    assert {row.object_id for row in receipts} == {first.id, second.id}
    assert all("New conversation" not in row.description for row in receipts)


def test_audit_failure_rolls_back_business_change(world):
    # A failed audit insert must not leave an unaudited account change committed.
    from sqlalchemy import event

    db, actor, _ = world
    set_audit_actor(db, actor)

    def reject_receipt(_connection, _cursor, statement, _parameters, _context, _many):
        # Simulate unavailable audit storage after the account UPDATE has succeeded.
        if statement.startswith("INSERT INTO audit_record"):
            raise RuntimeError("Audit storage unavailable")

    event.listen(engine, "before_cursor_execute", reject_receipt)
    try:
        with pytest.raises(RuntimeError, match="Audit storage unavailable"):
            db.execute(update(User).where(User.id == actor.id).values(role="guest"))
        db.commit()
    finally:
        event.remove(engine, "before_cursor_execute", reject_receipt)
    db.expire_all()
    assert actor.role == "admin"
    assert records(db, actor) == []


def test_domain_ownership_and_responsibility_changes_are_audited(world):
    # Ownership transfers record the domain update and both responsibility transitions.
    from app.domains import service as domains
    from app.domains.schemas import DomainWrite

    db, actor, ids = world
    target = users.create_user(
        DBModel(
            username=f"owner-{uuid4().hex}",
            email="owner@example.test",
            password="Audit-Owner-42!",
        ),
        db,
        actor,
    )
    ids.append(target.id)
    domain = domains.create_domain(
        DomainWrite(
            name=f"domain-{uuid4().hex}",
            description="Private description",
            functional_owner_id=actor.id,
        ),
        db,
        actor,
    )
    domains.update_domain(
        domain.id,
        DomainWrite(
            name=domain.name,
            description=domain.description,
            functional_owner_id=target.id,
        ),
        db,
        actor,
    )
    receipts = records(db, actor)
    assert any(
        row.operation == "update"
        and row.object_type == "domain"
        and row.object_id == str(domain.id)
        and "functional_owner_id" in row.description
        for row in receipts
    )
    assert [
        row.operation
        for row in receipts
        if row.object_type == "user_domain_responsibility"
    ] == ["create", "delete", "create"]
    domains.delete_domain(domain.id, db, actor)
    assert any(
        row.operation == "delete"
        and row.object_type == "domain"
        and row.object_id == str(domain.id)
        for row in records(db, actor)
    )
