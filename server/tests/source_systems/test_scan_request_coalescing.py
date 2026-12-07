"""Real PostgreSQL queued-only equivalence, attribution and race regressions."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from time import monotonic
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.assets.service import _utcnow
from app.core.database.session import SessionLocal
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import (
    SourceScanSubmission,
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.users.model import User
from tests.source_systems.test_sync_jobs_mysql import source_id as source_id


@pytest.fixture
def requester():
    # Each test owns a separate human authority; unrelated users must never share an execution.
    with SessionLocal() as db, db.begin():
        user = User(username=uuid4().hex, password="unused", email="", role="admin")
        db.add(user)
        db.flush()
        return user.id


def submit(source_id, requester, key=None, **kwargs):
    # Independent committed sessions reproduce ordinary API submissions and lost acknowledgement retries.
    with SessionLocal() as db, db.begin():
        run = enqueue_source_sync(
            db.get_one(SourceSystem, source_id),
            db,
            requested_by_id=requester,
            request_key=key,
            **kwargs,
        )
        return run.id, run.submission_id, run.submission_outcome, run.submission_message


def test_minute_burst_preserves_submissions_and_coalesces(source_id, requester):
    # Distinct intentions share unstarted work, while a retry consumes no additional logical submission.
    started = monotonic()
    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(
            pool.map(lambda n: submit(source_id, requester, f"burst-{n}"), range(12))
        )
    assert monotonic() - started < 60
    assert len({row[0] for row in outcomes}) == 1
    assert len({row[1] for row in outcomes}) == 12
    assert sum(row[2] == "created" for row in outcomes) == 1
    assert sum(row[2] == "coalesced" for row in outcomes) == 11
    assert "equivalent scan is already queued" in next(
        row[3] or "" for row in outcomes if row[2] == "coalesced"
    )
    assert submit(source_id, requester, "burst-3")[:2] == outcomes[3][:2]
    with SessionLocal() as db:
        rows = list(
            db.scalars(
                select(SourceScanSubmission).where(
                    SourceScanSubmission.run_id == outcomes[0][0]
                )
            )
        )
        assert len(rows) == 12
        assert {row.requested_by_id for row in rows} == {requester}
        assert {row.origin for row in rows} == {"manual"}
        assert max(row.created_at for row in rows) - min(
            row.created_at for row in rows
        ) < timedelta(minutes=1)


def test_scope_normalization_preserves_exact_boundaries(source_id, requester):
    # Scope ordering is immaterial; case, saved scope and explicit empty selections remain distinct.
    first = submit(
        source_id,
        requester,
        "one",
        requested_scope={"catalogs": ["B", "a"], "schemas": ["s"]},
    )
    assert (
        submit(
            source_id,
            requester,
            "two",
            requested_scope={"schemas": ["s"], "catalogs": ["a", "B"]},
        )[0]
        == first[0]
    )
    for scope in (
        None,
        {"catalogs": ["a", "b"], "schemas": ["s"]},
        {"catalogs": ["a", "B"]},
        {"schemas": []},
        {"schemas": ["s"]},
        {"catalogs": ["a", "B"], "schemas": ["s"], "include_columns": False},
    ):
        assert submit(source_id, requester, requested_scope=scope)[0] != first[0]
    with pytest.raises(HTTPException, match="different scan request"):
        submit(source_id, requester, "two", requested_scope={"schemas": ["different"]})


@pytest.mark.parametrize(
    "state", ["running", "parked", "succeeded", "cancelled", "failed"]
)
def test_never_join_started_or_terminal_work(source_id, requester, state):
    # Raw queued status can represent an already-started Unity coordinator and is not fresh queued work.
    first = submit(source_id, requester, "first")
    with SessionLocal() as db, db.begin():
        run = db.get_one(SourceSystemSyncRun, first[0])
        run.status = "queued" if state == "parked" else state
        run.started_at = _utcnow()
    second = submit(source_id, requester, "second")
    assert first[0] != second[0]
    assert submit(source_id, requester, "first")[:2] == first[:2]
    assert submit(source_id, requester, "second")[:2] == second[:2]


@pytest.mark.parametrize(
    "change",
    [
        "lineage",
        "source_domain",
        "connection",
        "policy",
        "group",
        "user",
        "actor",
        "job_kind",
    ],
)
def test_configuration_and_authority_boundaries(
    source_id, requester, change, monkeypatch
):
    # Matching content alone is insufficient; every pinned policy, option and authority must also match.
    first = submit(source_id, requester)
    kwargs = {}
    with SessionLocal() as db, db.begin():
        source = db.get_one(SourceSystem, source_id)
        if change == "lineage":
            source.import_lineage = True
        elif change == "source_domain":
            source.environment = "changed-source-configuration"
        elif change == "connection":
            db.scalars(
                select(SourceSystemConnection).where(
                    SourceSystemConnection.source_system_id == source_id
                )
            ).one().credential_version += 1
        elif change == "policy":
            source.active_scan_policy_id = None
        elif change == "user":
            db.get_one(User, requester).email = "changed@example.test"
        elif change == "actor":
            other = User(
                username=uuid4().hex, password="unused", email="", role="admin"
            )
            db.add(other)
            db.flush()
            requester = other.id
        elif change == "job_kind":
            kwargs["job_kind"] = "catalog"
    if change == "group":
        from app.source_systems import filter_group_service

        original = filter_group_service.snapshot

        def changed(*args, **kw):
            # A changed delegated snapshot must never join the older pinned group policy.
            value = original(*args, **kw)
            return value.model_copy(update={"source_domain_id": 999})

        monkeypatch.setattr(filter_group_service, "snapshot", changed)
    assert submit(source_id, requester, **kwargs)[0] != first[0]


def test_unknown_authority_and_rollback_remain_conservative(source_id, requester):
    # Unattributed legacy callers stay independent; rollback cannot consume a key or leave an alias.
    first = submit(source_id, None, "unknown-one")
    assert submit(source_id, None, "unknown-two")[0] != first[0]
    with SessionLocal() as db:
        enqueue_source_sync(
            db.get_one(SourceSystem, source_id),
            db,
            requested_by_id=requester,
            request_key="rollback",
        )
        db.rollback()
    created = submit(source_id, requester, "rollback")
    assert created[2] == "created"
    with SessionLocal() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(SourceScanSubmission)
                .where(SourceScanSubmission.source_system_id == source_id)
            )
            == 3
        )


def test_scheduled_occurrences_share_only_scheduled_authority(source_id, requester):
    # A scheduler's trusted internal execution must not borrow a human or application execution identity.
    manual = submit(source_id, requester)
    one = submit(source_id, None, "schedule:one", trigger_type="scheduled")
    two = submit(source_id, None, "schedule:two", trigger_type="scheduled")
    assert one[0] == two[0] != manual[0]
    assert one[1] != two[1]


def test_submission_history_is_bounded_and_authorized(source_id, requester):
    # Administrators can inspect every intention without exposing keys, credentials or authority snapshots.
    from fastapi.testclient import TestClient

    from app.core.dependencies import get_current_user
    from app.main import app

    accepted = [submit(source_id, requester, f"page-{n}") for n in range(5)]
    with SessionLocal() as db:
        user = db.get_one(User, requester)
        app.dependency_overrides[get_current_user] = lambda: user
        try:
            client = TestClient(app)
            url = f"/source-systems/{source_id}/sync-runs/{accepted[0][0]}/submissions"
            first = client.get(url, params={"limit": 2})
            assert first.status_code == 200
            data = first.json()
            assert [row["id"] for row in data["items"]] == [
                row[1] for row in accepted[:2]
            ]
            assert data["next_after_id"] == accepted[1][1]
            assert set(data["items"][0]) == {
                "id",
                "run_id",
                "origin",
                "requested_by_id",
                "application_id",
                "created_at",
                "coalesced",
            }
            second = client.get(
                url, params={"after_id": data["next_after_id"], "limit": 100}
            ).json()
            assert [row["id"] for row in second["items"]] == [
                row[1] for row in accepted[2:]
            ]
            assert second["next_after_id"] is None
            assert client.get(url, params={"limit": 101}).status_code == 422
            assert (
                client.get(
                    url.replace(
                        f"/source-systems/{source_id}/", "/source-systems/999999/"
                    )
                ).status_code
                == 404
            )
            user.role = "guest"
            assert client.get(url).status_code == 403
        finally:
            app.dependency_overrides.pop(get_current_user, None)


def test_worker_claim_racing_submission_cannot_join_started_work(source_id, requester):
    # The shared Source mutex linearizes admission with claims across independent database connections.
    from threading import Barrier

    from app.source_systems.sync_service import _claim

    first = submit(source_id, requester, "first")
    ready = Barrier(2)

    def claim():
        # A real execution claim advances its ordinary generation and lease rather than forcing status.
        ready.wait(timeout=5)
        try:
            return _claim(first[0], SessionLocal)
        except HTTPException as error:
            # Workers ordinarily defer a busy skip-locked Source instead of treating it as lost work.
            assert error.status_code == 409 and "busy" in str(error.detail)
            return None

    def request():
        # Either sharing won before the claim or a new request waits; no started execution is joined.
        ready.wait(timeout=5)
        return submit(source_id, requester, "racing")

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(claim), pool.submit(request)
        lease, outcome = a.result(timeout=10), b.result(timeout=10)
    if lease is None:
        lease = _claim(first[0], SessionLocal)
    assert lease.run_id == first[0]
    with SessionLocal() as db:
        original = db.get_one(SourceSystemSyncRun, first[0])
        assert original.started_at is not None
        assert (outcome[0] == first[0]) == (outcome[2] == "coalesced")
        assert submit(source_id, requester, "after-claim")[0] != first[0]


def test_coalesced_rollback_leaves_original_request_and_counter_intact(
    source_id, requester
):
    # Failed acceptance cannot reserve an alias or consume another logical admission unit.
    first = submit(source_id, requester, "original")
    with SessionLocal() as db:
        pending = enqueue_source_sync(
            db.get_one(SourceSystem, source_id),
            db,
            requested_by_id=requester,
            request_key="uncertain",
        )
        assert pending.id == first[0] and pending.submission_outcome == "coalesced"
        db.rollback()
    with SessionLocal() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(SourceScanSubmission)
                .where(SourceScanSubmission.run_id == first[0])
            )
            == 1
        )
    retry = submit(source_id, requester, "uncertain")
    assert retry[0] == first[0] and retry[2] == "coalesced"


def test_human_ui_and_api_keep_origins_when_sharing(source_id, requester):
    # The same authorized human may submit through two channels without creating redundant queued work.
    ui = submit(source_id, requester, "ui", trigger_type="manual")
    api = submit(source_id, requester, "api", trigger_type="api")
    assert ui[0] == api[0] and ui[1] != api[1]
    with SessionLocal() as db:
        rows = list(
            db.scalars(
                select(SourceScanSubmission)
                .where(SourceScanSubmission.run_id == ui[0])
                .order_by(SourceScanSubmission.id)
            )
        )
        assert [row.origin for row in rows] == ["manual", "api"]


def test_real_due_occurrences_preserve_each_submission(source_id):
    # Clock-supplied daily occurrences coalesce queued work without losing scheduled submission history.
    from app.source_systems.model import SourceSystemSyncSchedule
    from app.source_systems.scheduler import schedule_due_syncs

    now = _utcnow()
    with SessionLocal() as db, db.begin():
        db.add(
            SourceSystemSyncSchedule(
                source_system_id=source_id,
                is_enabled=True,
                interval_minutes=1440,
                next_run_at=now - timedelta(seconds=1),
            )
        )
    assert schedule_due_syncs(now=now) == 1
    assert schedule_due_syncs(now=now) == 0
    with SessionLocal() as db:
        due = db.scalars(
            select(SourceSystemSyncSchedule.next_run_at).where(
                SourceSystemSyncSchedule.source_system_id == source_id
            )
        ).one()
        assert due is not None
    assert schedule_due_syncs(now=due) == 1
    with SessionLocal() as db:
        runs = list(
            db.scalars(
                select(SourceSystemSyncRun).where(
                    SourceSystemSyncRun.source_system_id == source_id
                )
            )
        )
        assert len(runs) == 1
        submissions = list(
            db.scalars(
                select(SourceScanSubmission)
                .where(SourceScanSubmission.run_id == runs[0].id)
                .order_by(SourceScanSubmission.id)
            )
        )
        assert len(submissions) == 2
        assert [row.origin for row in submissions] == ["scheduled", "scheduled"]
        assert [row.coalesced for row in submissions] == [False, True]
