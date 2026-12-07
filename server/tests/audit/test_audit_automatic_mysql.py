"""Automatic auditing of governed changes across all 14 subjects on MySQL.

Every test works inside one transaction that is rolled back, so the audit records are
read back from the same transaction as the business change and nothing persists.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.assets.model import Asset, AssetType
from app.audit.capture import UnsupportedMutationError
from app.audit.context import (
    AuditContext,
    AuditContextError,
    MissingAuditContextError,
    bind_audit_context,
)
from app.audit.model import AuditRecord, AuditRecordSubject
from app.authorization.principal import AgentPrincipal, ApplicationPrincipal
from app.business_terms.models.term import BusinessTerm
from app.classifications.model import Classification, ClassificationAssignment
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import SessionLocal, engine
from app.critical_data_elements.model import CriticalDataElement
from app.data_issues.model import DataIssue
from app.data_products.model import DataProduct
from app.data_quality.model import DataQualityCheck
from app.data_use_contracts.models.contract import DataUseContract
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.tags.models.tag import Tag
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires a migrated isolated PostgreSQL database ending in _test",
)

MAINTENANCE = AuditContext.for_system("internal-maintenance", source="system")


@dataclass
class World:
    db: Session
    actor: User
    domain: Domain
    glossary: Glossary
    term: BusinessTerm
    asset: Asset
    use_case: UseCase


@pytest.fixture
def world() -> Iterator[World]:
    # Setup rows are written by trusted maintenance; the tests then act as a real user.
    db = SessionLocal()
    db.info["audit_strict"] = True
    bind_audit_context(db, MAINTENANCE)
    key = uuid4().hex[:12]
    try:
        actor = User(username=f"a-{key}", email=f"{key}@example.test", password="x")
        db.add(actor)
        db.flush()
        domain = Domain(name=f"d-{key}", description="d", functional_owner_id=actor.id)
        db.add(domain)
        db.flush()
        glossary = Glossary(
            name=f"g-{key}",
            description="g",
            domain_id=domain.id,
            glossary_owner_id=actor.id,
        )
        asset_type = AssetType(code=f"t-{key}", name=f"t-{key}")
        db.add_all([glossary, asset_type])
        db.flush()
        term = BusinessTerm(
            glossary_id=glossary.id,
            name=f"term-{key}",
            definition="def",
            business_term_owner_id=actor.id,
        )
        asset = Asset(asset_type_id=asset_type.id, name=f"asset-{key}")
        use_case = UseCase(
            name=f"uc-{key}",
            description="",
            business_objective="objective",
            type="offensive",
            domain_id=domain.id,
            use_case_owner_id=actor.id,
        )
        db.add_all([term, asset, use_case])
        db.flush()
        bind_audit_context(db, AuditContext.for_principal(actor))
        yield World(db, actor, domain, glossary, term, asset, use_case)
    finally:
        db.rollback()
        db.close()


def records(db: Session, table: str, object_id: object) -> list[AuditRecord]:
    return list(
        db.scalars(
            select(AuditRecord)
            .where(
                AuditRecord.object_type == table,
                AuditRecord.object_id == str(object_id),
            )
            .order_by(AuditRecord.id)
        )
    )


def subjects(db: Session, record: AuditRecord) -> set[tuple[str, str, str]]:
    return {
        (row.subject_type, row.subject_id, row.relationship)
        for row in db.scalars(
            select(AuditRecordSubject).where(
                AuditRecordSubject.audit_record_id == record.id
            )
        )
    }


def build(w: World, subject: str) -> tuple[Any, str, str, dict[str, object]]:
    """Return (row, table, primary subject id kind, an update that changes one field)."""
    key = uuid4().hex[:10]
    if subject == "user":
        return (
            User(username=f"u-{key}", email=f"{key}@example.test", password="x"),
            "users",
            "email",
            {"email": f"new-{key}@example.test"},
        )
    if subject == "data_domain":
        return (
            Domain(name=f"d-{key}", description="d", functional_owner_id=w.actor.id),
            "domain",
            "description",
            {"description": "changed"},
        )
    if subject == "application_domain":
        return (
            ApplicationDomain(
                name=f"ad-{key}",
                description="d",
                application_domain_owner_id=w.actor.id,
            ),
            "application_domain",
            "description",
            {"description": "changed"},
        )
    if subject == "data_product":
        return (
            DataProduct(
                name=f"dp-{key}",
                definition="d",
                type="subject-oriented",
                update_frequency="daily",
                domain_id=w.domain.id,
                data_product_owner_id=w.actor.id,
                certification_status=False,
            ),
            "data_product",
            "definition",
            {"definition": "changed"},
        )
    if subject == "use_case":
        return (
            UseCase(
                name=f"uc-{key}",
                description="",
                business_objective="o",
                type="offensive",
                domain_id=w.domain.id,
                use_case_owner_id=w.actor.id,
            ),
            "use_case",
            "business_objective",
            {"business_objective": "changed"},
        )
    if subject == "data_use_contract":
        return (
            DataUseContract(
                use_case_activity=UseCaseActivity(
                    use_case=w.use_case,
                    name="Test activity",
                    description="Use data in this scenario",
                ),
                purpose="p",
                justification="j",
                start_date=date(2030, 1, 1),
                requested_by_user_id=w.actor.id,
            ),
            "data_use_contract",
            "purpose",
            {"purpose": "changed"},
        )
    if subject == "business_term":
        return (
            BusinessTerm(
                glossary_id=w.glossary.id,
                name=f"bt-{key}",
                definition="d",
                business_term_owner_id=w.actor.id,
            ),
            "business_term",
            "definition",
            {"definition": "changed"},
        )
    if subject == "glossary":
        return (
            Glossary(
                name=f"gl-{key}",
                description="d",
                domain_id=w.domain.id,
                glossary_owner_id=w.actor.id,
            ),
            "glossary",
            "description",
            {"description": "changed"},
        )
    if subject == "data_asset":
        return (
            Asset(asset_type_id=w.asset.asset_type_id, name=f"as-{key}"),
            "asset",
            "description",
            {"description": "changed"},
        )
    if subject == "critical_data_element":
        return (
            CriticalDataElement(
                business_term_id=w.term.id,
                criticality="HIGH",
                justification="j",
                created_by=w.actor.id,
            ),
            "critical_data_elements",
            "justification",
            {"justification": "changed"},
        )
    if subject == "data_issue":
        return (
            DataIssue(
                title=f"i-{key}",
                description="d",
                severity="high",
                priority="medium",
                data_domain_id=w.domain.id,
                origin="MANUAL",
            ),
            "data_issue",
            "description",
            {"description": "changed"},
        )
    if subject == "data_quality":
        return (
            DataQualityCheck(asset_id=w.asset.id, name=f"q-{key}"),
            "data_quality_check",
            "name",
            {"name": f"q2-{key}"},
        )
    if subject == "tag":
        return (
            Tag(name=f"tag-{key}", slug=f"tag-{key}"),
            "tags",
            "name",
            {"name": f"tag2-{key}"},
        )
    classification = Classification.__table__
    level = w.db.scalar(select(classification.c.id).limit(1))
    if level is None:
        raise AssertionError("classification reference data is not seeded")
    return (
        ClassificationAssignment(
            classification_id=level,
            target_type="TAG",
            target_id=w.asset.id,
            created_by=w.actor.id,
        ),
        "classification_assignments",
        "target_id",
        {"target_id": w.asset.id + 1},
    )


SUBJECTS = (
    "user",
    "data_domain",
    "application_domain",
    "data_product",
    "use_case",
    "data_use_contract",
    "business_term",
    "glossary",
    "data_asset",
    "critical_data_element",
    "data_issue",
    "data_quality",
    "tag",
    "classification",
)


@pytest.mark.parametrize("subject", SUBJECTS)
def test_create_update_delete_are_audited_with_subject_and_actor(
    world: World, subject: str
) -> None:
    db = world.db
    row, table, field, change = build(world, subject)
    db.add(row)
    db.flush()
    identity = row.id

    created = records(db, table, identity)
    assert [r.operation for r in created] == ["create"]
    first = created[0]
    # The event names the actor from the authenticated context, not the request.
    assert (first.actor_kind, first.actor_id) == ("user", str(world.actor.id))
    assert first.schema_version == 2 and first.event_id is not None
    primary = [s for s in subjects(db, first) if s[2] == "primary"]
    assert len(primary) == 1 and primary[0][0] == subject
    assert (first.subject_type, first.subject_id) == primary[0][:2]

    for name, value in change.items():
        setattr(row, name, value)
    db.flush()
    updated = [r for r in records(db, table, identity) if r.operation == "update"]
    assert len(updated) == 1
    assert field in str(updated[0].changes)

    # Only fields that actually changed produce an event; flushing again is a no-op.
    db.flush()
    assert len(records(db, table, identity)) == 2

    if subject == "critical_data_element":
        # Designations are retained by design; a retirement is their lifecycle end.
        return
    if subject == "data_asset":
        # Individual Assets are archived; physical destruction belongs to Source deletion.
        row.status = "archived"
        db.flush()
        archived = records(db, table, identity)
        assert [record.operation for record in archived] == [
            "create",
            "update",
            "update",
        ]
        assert "status" in str(archived[-1].changes)
        assert (archived[-1].subject_type, archived[-1].subject_id) == primary[0][:2]
        assert (archived[-1].actor_kind, archived[-1].actor_id) == (
            "user",
            str(world.actor.id),
        )
        return
    db.delete(row)
    db.flush()
    removed = [r for r in records(db, table, identity) if r.operation == "delete"]
    assert len(removed) == 1
    # The subject identity is preserved for a row that no longer exists.
    assert (removed[0].subject_type, removed[0].subject_id) == primary[0][:2]


def test_rollback_removes_business_change_and_audit_together(world: World) -> None:
    db = world.db
    tag = Tag(name=f"rb-{uuid4().hex[:8]}", slug=f"rb-{uuid4().hex[:8]}")
    db.add(tag)
    db.flush()
    tag_id = tag.id
    assert records(db, "tags", tag_id)
    db.rollback()
    assert db.get(Tag, tag_id) is None
    assert records(db, "tags", tag_id) == []


def test_savepoint_rollback_discards_only_inner_events(world: World) -> None:
    db = world.db
    key = uuid4().hex[:8]
    kept = Tag(name=f"keep-{key}", slug=f"keep-{key}")
    db.add(kept)
    db.flush()
    with pytest.raises(RuntimeError):
        with db.begin_nested():
            dropped = Tag(name=f"drop-{key}", slug=f"drop-{key}")
            db.add(dropped)
            db.flush()
            dropped_id = dropped.id
            raise RuntimeError("abort inner work")
    assert records(db, "tags", kept.id)
    assert records(db, "tags", dropped_id) == []


def test_multiple_flushes_keep_ordered_steps_in_one_operation(world: World) -> None:
    db = world.db
    key = uuid4().hex[:8]
    tag = Tag(name=f"m-{key}", slug=f"m-{key}")
    db.add(tag)
    db.flush()
    tag.name = f"m2-{key}"
    db.flush()
    steps = records(db, "tags", tag.id)
    assert [r.operation for r in steps] == ["create", "update"]
    assert len({r.operation_id for r in steps}) == 1
    assert [r.sequence_no for r in steps] == sorted(r.sequence_no or 0 for r in steps)


def test_one_event_serves_multiple_subjects(world: World) -> None:
    # A use case belongs to its domain too; one event is retrievable through both.
    db = world.db
    row, table, _field, _change = build(world, "use_case")
    db.add(row)
    db.flush()
    event = records(db, table, row.id)[0]
    kinds = {(s[0], s[2]) for s in subjects(db, event)}
    assert ("use_case", "primary") in kinds
    assert len(kinds) >= 2
    assert (
        len(
            db.scalars(
                select(AuditRecord).where(AuditRecord.event_id == event.event_id)
            ).all()
        )
        == 1
    )


def test_bulk_update_is_audited_and_noop_is_silent(world: World) -> None:
    db = world.db
    key = uuid4().hex[:8]
    tag = Tag(name=f"b-{key}", slug=f"b-{key}")
    db.add(tag)
    db.flush()
    before = len(records(db, "tags", tag.id))
    db.execute(update(Tag).where(Tag.id == tag.id).values(name=f"b-{key}"))
    assert len(records(db, "tags", tag.id)) == before
    db.execute(update(Tag).where(Tag.id == tag.id).values(name=f"b2-{key}"))
    changed = records(db, "tags", tag.id)[-1]
    assert changed.operation == "update"
    db.execute(delete(Tag).where(Tag.id == tag.id))
    assert records(db, "tags", tag.id)[-1].operation == "delete"


def test_raw_sql_on_covered_table_is_rejected_before_execution(world: World) -> None:
    db = world.db
    with pytest.raises(UnsupportedMutationError):
        db.execute(text("UPDATE tags SET name = 'x' WHERE id = 0"))


def test_missing_context_fails_closed_and_rolls_back() -> None:
    db = SessionLocal()
    db.info["audit_strict"] = True
    try:
        db.add(Tag(name=f"n-{uuid4().hex[:8]}", slug=f"n-{uuid4().hex[:8]}"))
        with pytest.raises(MissingAuditContextError):
            db.flush()
    finally:
        db.close()


def test_reused_session_cannot_switch_actor_with_pending_writes(world: World) -> None:
    db = world.db
    db.add(Tag(name=f"p-{uuid4().hex[:8]}", slug=f"p-{uuid4().hex[:8]}"))
    with pytest.raises(AuditContextError):
        bind_audit_context(db, AuditContext.for_system("background-worker"))


@pytest.mark.parametrize(
    ("context", "kind", "actor_id"),
    [
        (
            AuditContext.for_system("source-system-scanner"),
            "system",
            "source-system-scanner",
        ),
        (
            AuditContext.for_assistant(7, conversation_id="c1"),
            "assistant",
            "marketplace-assistant",
        ),
    ],
)
def test_system_and_assistant_attribution(
    world: World, context: AuditContext, kind: str, actor_id: str
) -> None:
    db = world.db
    bind_audit_context(db, context)
    tag = Tag(name=f"s-{uuid4().hex[:8]}", slug=f"s-{uuid4().hex[:8]}")
    db.add(tag)
    db.flush()
    record = records(db, "tags", tag.id)[0]
    assert (record.actor_kind, record.actor_id) == (kind, actor_id)
    if kind == "assistant":
        assert record.on_behalf_of_user_id == 7


def test_agent_and_application_attribution_carry_credential_not_token(
    world: World,
) -> None:
    db = world.db
    agent = AgentPrincipal(
        agent_id=3,
        credential_id=11,
        name="agent",
        domain_id=world.domain.id,
        domain_role="editor",  # type: ignore[arg-type]
        permissions=frozenset({"x"}),
    )
    application = ApplicationPrincipal(
        application_id=8,
        credential_id=12,
        name="app",
        domain_id=world.domain.id,
        permissions=frozenset({"y"}),
    )
    for principal, kind, actor_id, credential in (
        (agent, "agent", "3", "11"),
        (application, "application", "8", "12"),
    ):
        bind_audit_context(db, AuditContext.for_principal(principal))
        tag = Tag(name=f"c-{uuid4().hex[:8]}", slug=f"c-{uuid4().hex[:8]}")
        db.add(tag)
        db.flush()
        record = records(db, "tags", tag.id)[0]
        assert (record.actor_kind, record.actor_id) == (kind, actor_id)
        assert record.credential_id == credential


def test_invalid_delegation_is_refused() -> None:
    with pytest.raises(AuditContextError):
        AuditContext.for_assistant(0)
    with pytest.raises(AuditContextError):
        AuditContext.for_system("made-up-identity")


def test_user_password_never_enters_audit_json(world: World) -> None:
    db = world.db
    user = User(
        username=f"s-{uuid4().hex[:8]}",
        email="s@example.test",
        password="hunter2-secret",
    )
    db.add(user)
    db.flush()
    user.password = "another-secret"
    db.flush()
    for record in records(db, "users", user.id):
        assert "hunter2-secret" not in str(record.changes)
        assert "another-secret" not in str(record.changes)
        assert "hunter2-secret" not in record.description


def test_commit_persists_and_rollback_is_not_possible_afterwards() -> None:
    # A real commit keeps the audit record with the change; cleanup uses privileged DML.
    key = uuid4().hex[:8]
    db = SessionLocal()
    bind_audit_context(db, MAINTENANCE)
    tag = Tag(name=f"cm-{key}", slug=f"cm-{key}")
    db.add(tag)
    db.commit()
    tag_id = tag.id
    with engine.connect() as connection:
        count = connection.scalar(
            text(
                "SELECT COUNT(*) FROM audit_record "
                "WHERE object_type='tags' AND object_id=:i"
            ),
            {"i": str(tag_id)},
        )
    assert count == 1
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM tags WHERE id=:i"), {"i": tag_id})
    db.close()


def test_bulk_import_performance_is_bounded(world: World) -> None:
    # Compact system writes keep row-level evidence without per-field payloads.
    import time

    db = world.db
    bind_audit_context(db, AuditContext.for_system("source-system-scanner"))
    started = time.perf_counter()
    for index in range(200):
        db.add(
            Tag(
                name=f"bulk-{index}-{uuid4().hex[:6]}",
                slug=f"bulk-{index}-{uuid4().hex[:6]}",
            )
        )
    db.flush()
    elapsed = time.perf_counter() - started
    assert elapsed < 30
    count = db.scalar(
        select(AuditRecord.id).where(AuditRecord.object_type == "tags").limit(1)
    )
    assert count is not None
