"""Real PostgreSQL investigation filters, stable cursor paging and safe exports."""

import csv
import io
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import func, select, text

from app.audit import explorer
from app.audit.explorer_schemas import AuditSearch
from app.audit.model import AuditRecord, AuditRecordSubject
from app.audit.vocabulary import AUDIT_SUBJECT_TYPES
from app.core.database.session import SessionLocal, engine
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated migrated PostgreSQL _test database",
)


@pytest.fixture
def history(mysql_catalogue):
    # A rollback isolates these synthetic records without deleting retained application history.
    with SessionLocal() as db:
        actor = User(
            username="explorer_" + uuid4().hex,
            email=uuid4().hex + "@example.test",
            password="private",
            role="admin",
            firstname="Avery",
            lastname="AuditExaminer",
        )
        db.add(actor)
        db.flush()
        stamp = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=1)
        records = []
        for number, kind in enumerate(AUDIT_SUBJECT_TYPES):
            row = AuditRecord(
                timestamp=stamp,
                actor_kind="user",
                actor_id=str(actor.id),
                user_id=actor.id,
                operation="update",
                object_type=explorer.SUBJECTS[kind][1],
                object_id=str(900000 + number),
                description="Updated status",
                event_id=str(uuid4()),
                schema_version=2,
                event_category="mutation",
                subject_type=kind,
                subject_id=str(900000 + number),
                source="api",
                outcome="success",
                data_domain_id=900001,
                application_domain_id=900002,
                changes={
                    "status": {
                        "before": {
                            "present": True,
                            "type": "string",
                            "value": "proposed",
                        },
                        "after": {
                            "present": True,
                            "type": "string",
                            "value": "approved",
                        },
                    },
                    "password": {"before": {"present": True, "value": "MUST_NOT_LEAK"}},
                },
                event_metadata={"secret": "MUST_NOT_LEAK", "reason": "governance"},
            )
            db.add(row)
            db.flush()
            records.append(row)
            db.add(
                AuditRecordSubject(
                    audit_record_id=row.id,
                    subject_type=kind,
                    subject_id=row.subject_id,
                    relationship="primary",
                )
            )
        db.add(
            AuditRecordSubject(
                audit_record_id=records[0].id,
                subject_type="data_product",
                subject_id="linked-815",
                relationship="related",
            )
        )
        db.add(
            AuditRecord(
                timestamp=stamp,
                actor_kind="anonymous",
                operation="authenticate",
                object_type="security_event",
                object_id="invalid_credentials",
                description="Authentication failed",
                event_id=str(uuid4()),
                schema_version=2,
                event_category="security",
                source="api",
                outcome="failure",
            )
        )
        legacy = AuditRecord(
            timestamp=stamp - timedelta(seconds=1),
            actor_kind="system",
            operation="update",
            object_type="domain",
            object_id="legacy-42",
            description="Legacy change",
        )
        db.add(legacy)
        db.flush()
        filters = AuditSearch(
            date_from=(stamp - timedelta(minutes=1)).replace(tzinfo=UTC),
            date_to=(stamp + timedelta(minutes=1)).replace(tzinfo=UTC),
        )
        try:
            yield db, actor, records, legacy, filters
        finally:
            db.rollback()


def test_all_subjects_and_combined_filters(history):
    # Primary and related matches combine with historical actor, domain and execution filters.
    db, actor, records, _, filters = history
    for row in records:
        criteria = filters.model_copy(
            update={
                "subject_type": row.subject_type,
                "subject_id": row.subject_id,
                "actor_kind": "user",
                "actor_id": str(actor.id),
                "operation": "update",
                "source": "api",
                "outcome": "success",
                "data_domain_id": 900001,
                "application_domain_id": 900002,
            }
        )
        result = explorer.search_records(db, actor, criteria)
        assert [item.id for item in result.items] == [row.id]
    linked = explorer.search_records(
        db,
        actor,
        filters.model_copy(
            update={"subject_type": "data_product", "subject_id": "linked-815"}
        ),
    )
    assert [item.id for item in linked.items] == [records[0].id]
    assert (
        explorer.search_records(
            db, actor, filters.model_copy(update={"source": "mcp"})
        ).items
        == []
    )
    assert (
        len(
            explorer.search_records(
                db, actor, filters.model_copy(update={"outcome": "failure"})
            ).items
        )
        == 1
    )


def test_statistics_deduplicate_subjects_and_unknown_actors(history):
    # A primary association repeats its canonical subject but must be counted only once.
    db, actor, records, _, filters = history
    page = explorer.search_records(db, actor, filters)
    assert (
        page.statistics.subjects_changed == 16
    )  # 14 primaries, related Product, legacy Domain
    assert (
        page.statistics.unique_actors == 1
    )  # anonymous and unknown system identity excluded
    assert page.statistics.event_count == 16
    assert page.statistics.latest_event_at is not None
    assert len(page.items) == 16
    assert (
        explorer.statistics(
            db,
            explorer.filtered_conditions(
                db, filters, explorer.read_snapshot(db, actor, filters, page.snapshot)
            ),
        )
        == page.statistics
    )


def test_cursor_ties_insertions_and_tampering(history):
    # Keyset navigation remains stable when a newer or backdated receipt arrives between pages.
    db, actor, records, _, filters = history
    first = explorer.search_records(db, actor, filters, limit=3)
    assert first.next_cursor
    db.add(
        AuditRecord(
            timestamp=records[0].timestamp,
            actor_kind="system",
            actor_id="background-worker",
            operation="update",
            object_type="domain",
            object_id="inserted",
            description="Arrived after snapshot",
        )
    )
    db.flush()
    seen = list(first.items)
    cursor = first.next_cursor
    while cursor:
        page = explorer.search_records(db, actor, filters, cursor=cursor, limit=3)
        assert page.statistics == first.statistics
        seen += page.items
        cursor = page.next_cursor
    assert len(seen) == len({item.id for item in seen}) == 16
    assert [item.id for item in seen] == sorted(
        [item.id for item in seen[:-1]], reverse=True
    ) + [seen[-1].id]
    for token, criteria in [
        (first.snapshot + "x", filters),
        (first.snapshot, filters.model_copy(update={"source": "api"})),
    ]:
        with pytest.raises(HTTPException) as error:
            explorer.search_records(db, actor, criteria, token)
        assert error.value.status_code == 422
    with pytest.raises(HTTPException):
        explorer.search_records(
            db, User(id=actor.id + 1, role="admin"), filters, first.snapshot
        )


def test_search_detail_legacy_and_redaction(history):
    # Names use bounded current identity lookups; exact IDs survive profile or subject deletion.
    db, actor, records, legacy, filters = history
    by_name = explorer.search_records(
        db, actor, filters.model_copy(update={"q": actor.username})
    )
    assert len(by_name.items) == 14
    assert (
        len(
            explorer.search_records(
                db, actor, filters.model_copy(update={"q": "Avery AuditExaminer"})
            ).items
        )
        == 14
    )
    assert (
        len(
            explorer.search_records(
                db, actor, filters.model_copy(update={"q": records[0].event_id})
            ).items
        )
        == 1
    )
    assert (
        len(
            explorer.search_records(
                db, actor, filters.model_copy(update={"q": "linked-815"})
            ).items
        )
        == 1
    )
    detail = explorer.event_detail(db, actor, records[0].event_id)
    assert len(detail.subjects) == 2
    assert "MUST_NOT_LEAK" not in detail.model_dump_json()
    old = explorer.event_detail(db, actor, str(legacy.id))
    assert old.schema_version == 1 and old.subject_type == "data_domain"
    assert old.changes is None and old.source is None
    with pytest.raises(HTTPException) as error:
        explorer.event_detail(db, actor, str(uuid4()))
    assert error.value.status_code == 404
    before = db.scalar(select(func.count()).select_from(AuditRecord))
    explorer.search_records(db, actor, filters)
    assert db.scalar(select(func.count()).select_from(AuditRecord)) == before


def test_export_snapshot_filters_limit_and_formula_protection(history, monkeypatch):
    # Authorized exports preserve UTC/identifiers and never reintroduce redacted values.
    db, actor, records, _, filters = history
    criteria = filters.model_copy(update={"subject_type": "user"})
    page = explorer.search_records(db, actor, criteria)
    # Test transport data at the serialization boundary without mutating append-only evidence.
    original = explorer.enrich

    def formula(db, rows):
        entries = original(db, rows)
        for entry in entries:
            entry.description = '=HYPERLINK("malicious")'
        return entries

    monkeypatch.setattr(explorer, "enrich", formula)
    payload = explorer.export_records(db, actor, criteria, page.snapshot, "json")
    entries = json.loads(payload)
    assert len(entries) == 1 and entries[0]["id"] == records[0].id
    assert entries[0]["timestamp"].endswith("Z")
    assert "MUST_NOT_LEAK" not in payload
    csv_rows = list(
        csv.DictReader(
            io.StringIO(
                explorer.export_records(
                    db, actor, criteria, page.snapshot, "csv"
                ).lstrip("\ufeff")
            )
        )
    )
    assert csv_rows[0]["description"].startswith("'=")
    monkeypatch.setattr(explorer, "MAX_EXPORT", 1)
    with pytest.raises(HTTPException) as error:
        explorer.export_records(db, actor, filters, None, "csv")
    assert error.value.status_code == 422


def test_text_search_bound_and_date_exclusion(history, monkeypatch):
    # Oversized name searches fail explicitly; time bounds are start-inclusive/end-exclusive.
    db, actor, records, _, filters = history
    monkeypatch.setattr(explorer, "MAX_SEARCH_CANDIDATES", 1)
    with pytest.raises(HTTPException) as error:
        explorer.search_records(db, actor, filters.model_copy(update={"q": "test"}))
    assert error.value.status_code == 422
    excluded = filters.model_copy(
        update={
            "date_from": records[0].timestamp.replace(tzinfo=UTC)
            - timedelta(minutes=1),
            "date_to": records[0].timestamp.replace(tzinfo=UTC),
        }
    )
    assert explorer.search_records(db, actor, excluded).statistics.event_count == 1


def test_explain_uses_existing_timestamp_index(mysql_catalogue):
    # A recent investigation reads a selective slice of retained history, not every row in a tiny fixture.
    catalogue, _ = mysql_catalogue
    with catalogue.connect() as connection, connection.begin():
        stamp = datetime.now(UTC).replace(tzinfo=None)
        connection.execute(
            text(
                "INSERT INTO audit_record "
                "(timestamp, actor_kind, operation, object_type, object_id, description) "
                "SELECT CAST(:stamp AS TIMESTAMP) "
                "- CASE WHEN n <= 19950 THEN INTERVAL '365 days' ELSE INTERVAL '0 days' END "
                "+ n * INTERVAL '1 microsecond', "
                "'system', 'update', 'domain', n::text, 'Synthetic retained history' "
                "FROM generate_series(1, 20000) AS sample(n)"
            ),
            {"stamp": stamp},
        )
        # Refresh the real planner's statistics; leave sequential/index scans and all cost settings untouched.
        connection.execute(text("ANALYZE audit_record"))
        raw_plan = connection.scalar(
            text(
                "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "
                "SELECT id FROM audit_record WHERE timestamp >= :start "
                "ORDER BY timestamp DESC, id DESC LIMIT 26"
            ),
            {"start": stamp - timedelta(days=30)},
        )
        plan = TypeAdapter(list[dict[str, JsonValue]]).validate_python(raw_plan)
        assert len(plan) == 1
        root = plan[0]["Plan"]
        assert isinstance(root, dict) and root["Actual Rows"] == 26
        nodes = [root]
        indexes: set[str] = set()
        while nodes:
            node = nodes.pop()
            name = node.get("Index Name")
            if (
                isinstance(name, str)
                and node.get("Relation Name", "audit_record") == "audit_record"
            ):
                indexes.add(name)
            children = node.get("Plans", [])
            assert isinstance(children, list)
            for child in children:
                assert isinstance(child, dict)
                nodes.append(child)
        assert "ix_audit_record_timestamp" in indexes, plan


@pytest.mark.parametrize(
    "kind,source",
    [
        ("user", "api"),
        ("agent", "mcp"),
        ("application", "api"),
        ("assistant", "assistant"),
        ("system", "worker"),
        ("anonymous", "api"),
    ],
)
def test_every_actor_kind_and_execution_source(history, kind, source):
    # Each accountable identity type remains filterable without impersonating a human.
    db, admin, records, _, filters = history
    row = AuditRecord(
        timestamp=records[0].timestamp,
        actor_kind=kind,
        actor_id=None if kind == "anonymous" else "fixture-actor",
        operation="update",
        object_type="domain",
        object_id="actor-fixture",
        description="Actor fixture",
        source=source,
        outcome="success",
    )
    db.add(row)
    db.flush()
    criteria = filters.model_copy(
        update={"actor_kind": kind, "source": source, "q": "actor-fixture"}
    )
    result = explorer.search_records(db, admin, criteria)
    assert [entry.id for entry in result.items] == [row.id]
    assert result.items[0].actor_kind == kind


def test_http_details_statistics_and_export_use_the_same_filters(history):
    # Real endpoint serialization must preserve the service's authorization and snapshot semantics.
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.main import app

    db, admin, records, _, filters = history
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        client = TestClient(app)
        params = {
            key: value
            for key, value in filters.model_dump(mode="json").items()
            if value is not None
        }
        params["subject_type"] = "data_product"
        response = client.get("/admin/audit-log/records", params=params)
        assert response.status_code == 200
        page = response.json()
        assert len(page["items"]) == 2  # primary Product plus related User event
        stats = client.get(
            "/admin/audit-log/statistics",
            params={**params, "snapshot": page["snapshot"]},
        )
        assert stats.json() == page["statistics"]
        detail = client.get("/admin/audit-log/records/" + records[0].event_id)
        assert detail.status_code == 200 and len(detail.json()["subjects"]) == 2
        exported = client.get(
            "/admin/audit-log/export",
            params={**params, "snapshot": page["snapshot"], "format": "json"},
        )
        assert exported.status_code == 200 and len(exported.json()) == 2
        assert "MUST_NOT_LEAK" not in exported.text
        assert exported.headers["cache-control"] == "no-store"
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
