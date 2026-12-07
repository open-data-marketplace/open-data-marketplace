"""Verify deterministic Data Issue composition and development-only CLI safeguards."""

from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, Mock

import pytest
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.audit.context import current_audit_context
from app.audit.service import set_audit_actor
from app.business_terms.models.term import BusinessTerm
from app.data_issues.model import DataIssue, DataIssueEvent
from app.data_products.model import DataProduct
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from app.users.model import User
from scripts import seed_data_issues as seed_module
from scripts.reference_data_issues import (
    BASELINE_DOMAIN_KEYS,
    BUSINESS_CONTEXT,
    EXPECTED_CATEGORY,
    EXPECTED_OUTCOME,
    EXPECTED_SEVERITY,
    EXPECTED_STATUS,
    EXPECTED_SUBJECT,
    build_plan,
    validate_plan,
)
from scripts.seed_reference_data import DOMAINS


def test_plan_exact_distributions_and_governance_coverage() -> None:
    # Composition uses the ten actual canonical seed definitions, independently across business dimensions.
    keys = tuple(domain.key for domain in DOMAINS)
    plan = build_plan(keys)
    assert plan == build_plan(keys)
    assert Counter(row.domain_key for row in plan) == dict.fromkeys(keys, 6)
    assert set(keys) <= BUSINESS_CONTEXT.keys()
    for field, counts in (
        ("status", EXPECTED_STATUS),
        ("category", EXPECTED_CATEGORY),
        ("severity", EXPECTED_SEVERITY),
        ("subject_type", EXPECTED_SUBJECT),
    ):
        assert Counter(getattr(row, field) for row in plan) == counts
    assert Counter(row.outcome for row in plan if row.outcome) == EXPECTED_OUTCOME
    baseline = [row for row in plan if row.domain_key in BASELINE_DOMAIN_KEYS]
    assert sum(row.assigned for row in baseline) == 40
    assert sum(row.suggested for row in baseline) == 5
    assert all(2 <= row.actions <= 4 for row in plan if row.assigned)
    assert sum(row.retry for row in plan) == 1
    assert sum(row.comments for row in baseline) == 133
    assert sum(row.blocked for row in baseline) == 4
    assert sum(row.automated for row in baseline) == 12
    assert len({row.domain_key for row in plan if row.automated}) == len(keys)
    assert len({row.domain_key for row in plan if row.severity == "critical"}) >= 3
    assert all(row.status in {"NEW", "TRIAGE"} for row in plan if not row.assigned)


def test_country_plan_appends_six_stages_without_resampling_baseline() -> None:
    # Expanding or reordering authoritative domains cannot rewrite existing issue identities.
    from scripts.reference_catalog import COUNTRIES

    keys = tuple(domain.key for domain in DOMAINS)
    plan = build_plan(keys)
    assert plan == build_plan(tuple(reversed(keys)))
    assert tuple(row.domain_key for row in plan[:60]) == BASELINE_DOMAIN_KEYS * 6
    for country in COUNTRIES:
        rows = [row for row in plan if row.domain_key == country.key]
        assert {row.status for row in rows} == set(EXPECTED_STATUS)
        assert [row.key for row in rows] == [
            f"{country.key}.{slot:02}" for slot in range(1, 7)
        ]
        assert sum(row.automated for row in rows) == 1
        assert all(not row.automated or row.status == "IN_PROGRESS" for row in rows)


@pytest.mark.parametrize("keys", [(), ("customer",) * 10])
def test_plan_refuses_missing_or_replacement_domains(keys: tuple[str, ...]) -> None:
    # Missing prerequisites cannot silently become disconnected synthetic Domains.
    with pytest.raises(ValueError, match="ten distinct"):
        build_plan(keys)


def test_plan_rejects_ownerless_accepted_stage() -> None:
    # Preserve the assignment total while proving that eligibility is also checked per issue.
    plan = list(build_plan(tuple(domain.key for domain in DOMAINS)))
    assigned = next(i for i, row in enumerate(plan) if row.assigned)
    new = next(
        i for i, row in enumerate(plan) if not row.assigned and not row.suggested
    )
    plan[assigned] = replace(plan[assigned], assigned=False)
    plan[new] = replace(plan[new], assigned=True)
    with pytest.raises(ValueError, match="owner-required"):
        validate_plan(tuple(plan))


@pytest.mark.parametrize(
    "environment,database",
    [("PRODUCTION", "marketplace"), ("DEVELOPMENT", "wrong-database")],
)
def test_guard_refuses_writes_before_connecting(
    monkeypatch: pytest.MonkeyPatch, environment: str, database: str
) -> None:
    # Environment and exact database acknowledgement are enforced before any schema or seed work.
    monkeypatch.setattr(seed_module, "application_environment", lambda: environment)
    connect = Mock()
    monkeypatch.setattr(seed_module.engine, "connect", connect)
    with pytest.raises(RuntimeError):
        seed_module.run_seed(database_name=database)
    connect.assert_not_called()


def test_reference_cannot_create_future_history() -> None:
    # Explicit future dates must never generate events or comments that have not happened yet.
    with pytest.raises(RuntimeError, match="future"):
        seed_module.reference_time({}, datetime.now(UTC) + timedelta(days=1))


def test_preservation_compares_existing_values_not_just_counts() -> None:
    # Adding a row is allowed; replacing or changing an existing row aborts the seed.
    seed_module.assert_preserved(
        {"issue": {1: "same"}}, {"issue": {1: "same", 2: "new"}}
    )
    with pytest.raises(RuntimeError, match="Existing records"):
        seed_module.assert_preserved({"issue": {1: "before"}}, {"issue": {1: "after"}})


def test_reference_runner_registers_explicit_final_phase(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Registration is discoverable without running connector or prerequisite seed phases.
    from scripts.seed_reference_data import main

    monkeypatch.setattr("sys.argv", ["seed_reference_data", "--help"])
    with pytest.raises(SystemExit) as result:
        main()
    assert result.value.code == 0
    assert "--with-data-issues" in capsys.readouterr().out


@pytest.fixture
def issue_record() -> seed_module.SeededIssue:
    # Keep several distinct participants so attribution changes cannot pass as the same actor.
    people = tuple(User(id=i, username=f"participant-{i}") for i in range(1, 4))
    spec = next(
        row
        for row in build_plan(tuple(domain.key for domain in DOMAINS))
        if row.status == "PLANNED" and not row.automated
    )
    at = datetime(2026, 1, 1)
    product = DataProduct(id=11, name="Seed Product")
    inventory = seed_module.DomainInventory(
        domain=Domain(id=10, name="Seed Domain"),
        members=people,
        verifier=people[0],
        domain_owner=people[0],
        products=(product,),
        assets=(Asset(id=12, name="Seed Table"),),
        glossaries=(Glossary(id=13, name="Seed Glossary"),),
        terms=(BusinessTerm(id=14, name="Seed Term"),),
        sources=(SourceSystem(id=15, name="Seed Source"),),
        use_cases=(UseCase(id=16, name="Seed Use Case"),),
        quality=(),
    )
    return seed_module.SeededIssue(
        plan=spec,
        inventory=inventory,
        issue=DataIssue(
            id=20,
            status=spec.status,
            data_domain_id=inventory.domain.id,
            created_at=at - timedelta(days=30),
            target_at=at + timedelta(days=5),
        ),
        subject=product,
        subject_id=product.id,
        subject_name=product.name,
        reporter=people[1],
        owner=people[2],
        end=at,
        comments=[],
        actions=[],
        evidence=[],
        events=[],
        occurrences=[],
    )


@pytest.fixture
def actor_session() -> tuple[MagicMock, list[tuple[object, str]]]:
    # Keep the real actor-rebinding guard; emulate only flushing, without a database connection.
    db = MagicMock(spec=Session)
    db.info = {"audit_strict": True}
    db.new, db.dirty, db.deleted = [], [], []
    db.add.side_effect = db.new.append
    written: list[tuple[object, str]] = []

    def flush() -> None:
        context = current_audit_context(db)
        for row in [*db.new, *db.dirty, *db.deleted]:
            assert context is not None, "A pending seed write has no audit actor"
            if getattr(row, "id", None) is None:
                row.id = 1000 + len(written)
            written.append((row, context.actor_id))
        db.new.clear()
        db.dirty.clear()
        db.deleted.clear()

    db.flush.side_effect = flush
    return db, written


@pytest.mark.parametrize("phase", ["create_record", "add_actions", "add_comments"])
def test_participant_changes_flush_previous_history_under_its_original_actor(
    monkeypatch: pytest.MonkeyPatch,
    actor_session: tuple[MagicMock, list[tuple[object, str]]],
    issue_record: seed_module.SeededIssue,
    phase: str,
) -> None:
    # Reproduce production's pending-history guard at every participant-changing writer.
    db, written = actor_session
    previous_actor = User(id=99, username="previous-participant")
    set_audit_actor(db, previous_actor)
    pending = DataIssueEvent(
        issue_id=issue_record.issue.id, event_type="QUALITY_OBSERVATION"
    )
    db.add(pending)
    monkeypatch.setattr(seed_module, "target", Mock())
    monkeypatch.setattr(seed_module.comment_service, "target", Mock())
    db.scalar.return_value = None
    if phase == "create_record":
        seed_module.create_record(
            db, issue_record.plan, issue_record.inventory, issue_record.end, None
        )
    elif phase == "add_actions":
        seed_module.add_actions(db, issue_record)
        assert len(issue_record.actions) == issue_record.plan.actions >= 2
    else:
        seed_module.add_comments(db, issue_record)
        assert len(issue_record.comments) == issue_record.plan.comments >= 2
    db.flush()
    assert written[0] == (pending, str(previous_actor.id))
    for action in issue_record.actions:
        assert (action, str(action.assigned_to_id)) in written
        for event in issue_record.events:
            if (
                isinstance(event.new_value, dict)
                and event.new_value.get("action_id") == action.id
            ):
                assert (event, str(action.assigned_to_id)) in written
    for comment in issue_record.comments:
        assert (comment, str(comment.author_id)) in written
    db.commit.assert_not_called()
    db.rollback.assert_not_called()


def test_duplicate_links_flush_before_switching_to_issue_reporter(
    monkeypatch: pytest.MonkeyPatch,
    actor_session: tuple[MagicMock, list[tuple[object, str]]],
    issue_record: seed_module.SeededIssue,
) -> None:
    # Duplicate linking dirties existing cohort rows before the first reporter takes over.
    db, written = actor_session
    set_audit_actor(db, issue_record.inventory.verifier)
    for name, result in (
        ("manifests", {}),
        ("build_plan", (issue_record.plan,)),
        ("preflight", {issue_record.plan.domain_key: issue_record.inventory}),
        ("snapshot", {}),
        ("create_record", issue_record),
        ("verify", {}),
    ):
        monkeypatch.setattr(seed_module, name, Mock(return_value=result))

    def link_duplicate(_db: Session, _records: list[seed_module.SeededIssue]) -> None:
        db.dirty.append(issue_record.issue)

    monkeypatch.setattr(seed_module, "link_duplicate", link_duplicate)
    for name in (
        "add_quality",
        "add_actions",
        "add_evidence",
        "add_lifecycle",
        "add_revisions",
        "add_comments",
        "seal_manifest",
    ):
        monkeypatch.setattr(seed_module, name, Mock())
    report = seed_module.seed(db, reference=issue_record.end)
    assert report["created"] == 1
    assert written == [(issue_record.issue, str(issue_record.inventory.verifier.id))]
    context = current_audit_context(db)
    assert context is not None
    assert context.user_id == issue_record.reporter.id
    db.commit.assert_not_called()
