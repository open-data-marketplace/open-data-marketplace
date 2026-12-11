"""Verify full historical issue insertion and rerun preservation on isolated PostgreSQL."""

import asyncio
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from alembic import command
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.audit.context import clear_audit_context
from app.audit.service import set_audit_actor
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.comments.models import Comment
from app.core.database.session import SessionLocal, engine
from app.data_issues import history
from app.data_issues import service as issue_service
from app.data_issues.model import (
    DataIssue,
    DataIssueAction,
    DataIssueRevision,
    DataIssueSubject,
)
from app.data_issues.schemas import IssuePatch
from app.data_issues.service import _business_state
from app.data_products.model import DataProduct
from app.data_quality import service as quality_service
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.schemas import DataQualityCheckUpdate
from app.data_quality.scoring import (
    ASSESSMENT_FIELDS,
    load_asset_qualities,
    recalculate_asset_assessments,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.semantic_index import repository as semantic_repository
from app.semantic_index.indexing.fakes import FakeEmbeddingService, FakeVectorStores
from app.semantic_index.indexing.processor import SemanticIndexJobProcessor
from app.semantic_index.indexing.settings import WorkerSettings
from app.semantic_index.model import (
    SemanticDistanceMetric,
    SemanticIndexJob,
    SemanticIndexJobStatus,
    SemanticIndexRecord,
    SemanticIndexRecordStatus,
)
from app.semantic_index.model import SemanticEmbeddingType as Kind
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.representations.builder import MarketplaceRepresentationBuilder
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts import seed_data_issues as demo
from scripts.reference_domain_data_products import PRODUCTS
from scripts.seed_reference_data import DOMAINS

# Expected composition follows the same authoritative cohort as the complete seed workflow.
PLAN = demo.build_plan(tuple(domain.key for domain in DOMAINS))

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL database ending in _test",
)


def seed_catalogue(db: Session, at: datetime) -> None:
    # Share real canonical prerequisites between rollback, committed-session and browser tests.
    assert (db.get_bind().engine.url.database or "").endswith("_test")
    with db.begin_nested():
        old = at - timedelta(days=100)
        token = uuid4().hex
        quality_assets: list[int] = []
        asset_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        if asset_type is None:
            asset_type = AssetType(code="table", name="Table")
            db.add(asset_type)
            db.flush()
        for definition in DOMAINS:
            people = [
                User(
                    username=f"{token}-{definition.key}-{role}",
                    email=f"{token}-{definition.key}-{role}@example.test",
                    password="unused",
                    display_name=f"{definition.name} {role}",
                    firstname=definition.name,
                    lastname=role.title(),
                )
                for role in ("owner", "lead", "steward")
            ]
            db.add_all(people)
            db.flush()
            domain = Domain(
                name=definition.name,
                description=definition.description,
                functional_owner_id=people[0].id,
                parent_domain_id=(
                    db.scalar(
                        select(Domain.id).where(
                            Domain.name
                            == next(
                                item.name
                                for item in DOMAINS
                                if item.key == definition.parent_key
                            )
                        )
                    )
                    if definition.parent_key is not None
                    else None
                ),
            )
            db.add(domain)
            db.flush()
            db.add_all(
                [
                    UserDomainResponsibility(
                        user_id=person.id, domain_id=domain.id, role=role
                    )
                    for person, role in zip(
                        people,
                        ("data_domain_owner", "lead_data_steward", "steward"),
                        strict=True,
                    )
                ]
            )
            source = SourceSystem(
                code=f"{token}-{definition.key}",
                name=f"{definition.name} synthetic source",
                source_type="mysql",
                data_domain_id=domain.id,
            )
            glossary = Glossary(
                name=f"{token} {definition.name}",
                description="Synthetic glossary",
                domain_id=domain.id,
                glossary_owner_id=people[0].id,
            )
            db.add_all([source, glossary])
            db.flush()
            for product in (
                item for item in PRODUCTS if item.domain_key == definition.key
            ):
                db.add(
                    DataProduct(
                        name=product.name,
                        definition=product.description,
                        domain_id=domain.id,
                        data_product_owner_id=people[0].id,
                        type="subject-oriented",
                        update_frequency="daily",
                        certification_status=False,
                    )
                )
            db.add(
                UseCase(
                    name=f"{definition.name} planning",
                    description="Synthetic consumer",
                    business_objective="Verify issue routing",
                    type="defensive",
                    use_case_owner_id=people[2].id,
                    domain_id=domain.id,
                )
            )
            for index in range(2):
                term = BusinessTerm(
                    name=f"{definition.name} concept {index}",
                    definition="Synthetic stable definition",
                    glossary_id=glossary.id,
                    business_term_owner_id=people[0].id,
                    status="published",
                    created_at=old,
                    updated_at=old,
                )
                asset = Asset(
                    asset_type_id=asset_type.id,
                    name=f"{definition.key}_table_{index}",
                    source_system_id=source.id,
                )
                db.add_all([term, asset])
                db.flush()
                quality_assets.append(asset.id)
                revision = BusinessTermRevision(
                    business_term_id=term.id,
                    revision_number=1,
                    name=term.name,
                    definition=term.definition,
                    state="published",
                    created_by_id=people[0].id,
                    published_by_id=people[0].id,
                    published_at=old,
                    created_at=old,
                    updated_at=old,
                )
                db.add(revision)
                db.flush()
                term.published_revision_id = revision.id
                check = DataQualityCheck(
                    asset_id=asset.id,
                    name=f"{definition.name} identifier check {index}",
                    provider="synthetic",
                    status="active",
                )
                db.add(check)
                db.flush()
                for day, outcome in ((75, "fail"), (60, "fail"), (10, "pass")):
                    observed = at - timedelta(days=day)
                    execution = DataQualityExecution(
                        provider="synthetic",
                        external_instance=token,
                        external_execution_id=f"{definition.key}:{index}:{day}",
                        execution_status="completed",
                        started_at=observed,
                        completed_at=observed,
                    )
                    db.add(execution)
                    db.flush()
                    db.add(
                        DataQualityResult(
                            check_id=check.id,
                            execution_id=execution.id,
                            outcome=outcome,
                            record_status="current"
                            if outcome == "pass"
                            else "archived",
                            executed_at=observed,
                        )
                    )
            db.flush()
        recalculate_asset_assessments(db, quality_assets, commit=False, now=at)


@pytest.fixture(autouse=True)
def verification_request_budget(monkeypatch: pytest.MonkeyPatch):
    # These cases verify whole-catalogue content; dedicated throttle tests exercise refusal and Retry-After at normal limits.
    from app.core.rate_limiting import request_throttle

    monkeypatch.setenv("EXPENSIVE_RATE_LIMIT_REQUESTS_PER_MINUTE", "60000")
    monkeypatch.setenv("GLOBAL_RATE_LIMIT_REQUESTS_PER_MINUTE", "600000")
    request_throttle.cache_clear()
    yield
    request_throttle.cache_clear()


@pytest.fixture
def world(mysql_catalogue) -> Generator[tuple[Session, datetime], None, None]:
    # Keep ordinary tests rollback-only; committed visibility is exercised explicitly below.
    isolated, _config = mysql_catalogue
    with (
        isolated.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
            autoflush=False,
        ) as db,
    ):
        at = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
        seed_catalogue(db, at)
        try:
            yield db, at
        finally:
            transaction.rollback()


def test_seed_persists_exact_cohort_api_views_and_preserves_human_edits(
    world: tuple[Session, datetime],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A pre-existing human issue is included in overview totals but never adopted into the demo cohort.
    db, at = world
    inventory = demo.preflight(
        db, at, demo.build_plan(tuple(domain.key for domain in DOMAINS))
    )
    customer = inventory["customer"]
    set_audit_actor(db, customer.verifier)
    unrelated = DataIssue(
        title="Independent concern",
        description="Retain this human report",
        category="ACCESS",
        severity="low",
        priority="low",
        data_domain_id=customer.domain.id,
        reporter_id=customer.members[0].id,
        origin="MANUAL",
    )
    db.add(unrelated)
    db.flush()
    db.add(
        DataIssueSubject(
            issue_id=unrelated.id,
            role="PRIMARY",
            data_product_id=customer.products[0].id,
        )
    )
    db.flush()
    before = demo.snapshot(db)
    report = demo.seed(db, reference=at)
    assert report["created"] == len(PLAN) and report["total_issues"] == len(PLAN)
    assert report["comments"] == sum(item.comments for item in PLAN)
    assert report["actions"] == sum(item.actions + int(item.retry) for item in PLAN)
    assert (
        report["assigned"] == sum(item.assigned for item in PLAN)
        and report["unassigned"] == sum(not item.assigned for item in PLAN)
        and report["suggested_only"] == sum(item.suggested for item in PLAN)
    )
    assert report["automated_origin"] == sum(item.automated for item in PLAN)
    assert report["dq_occurrences"] == 3 * sum(item.automated for item in PLAN)
    assert report["open_target_dates"] == {
        "overdue": sum(item.target == "overdue" for item in PLAN),
        "future_target": sum(item.target == "future" for item in PLAN),
        "no_target": sum(item.target == "none" for item in PLAN),
    }
    demo.assert_preserved(before, demo.snapshot(db))
    assert demo.verify_api(db)["status"] == "PASS"
    row = db.get(DataIssue, next(iter(demo.manifests(db).values()))[0].issue_id)
    assert row is not None
    actor = next(
        item.verifier
        for item in inventory.values()
        if item.domain.id == row.data_domain_id
    )
    issue_service.edit_issue(
        db,
        actor,
        row.id,
        row.row_version,
        IssuePatch(
            expected_version=row.row_version,
            title="Human clarification retained on rerun",
        ),
    )
    comment = db.scalar(select(Comment).where(Comment.body.contains(row.reference)))
    if comment:
        comment.body = f"Human clarification for {row.reference}"
        comment.updated_at = datetime.now(UTC).replace(tzinfo=None)
    db.flush()
    edited = demo.snapshot(db)
    again = demo.seed(db)
    assert again["created"] == 0 and again["preserved"] == len(PLAN)
    demo.assert_preserved(edited, demo.snapshot(db))
    assert row.title == "Human clarification retained on rerun"
    with pytest.raises(RuntimeError, match="anchored"):
        demo.seed(db, reference=at - timedelta(days=1))
    monkeypatch.setattr(demo, "LIFECYCLE_VERSION", demo.LIFECYCLE_VERSION + 1)
    with pytest.raises(RuntimeError, match="Incompatible Data Issue seed history"):
        demo.seed(db)
    demo.assert_preserved(edited, demo.snapshot(db))


def test_seed_preserves_history_after_participants_are_disabled(
    world: tuple[Session, datetime],
) -> None:
    # Account suspension must not invalidate prior Issue ownership, actions, comments or reporting history.
    db, at = world
    demo.seed(db, reference=at)
    plan = demo.build_plan(tuple(domain.key for domain in DOMAINS))
    inventory = demo.preflight(db, at, plan)
    for domain in inventory.values():
        domain.members[-1].is_disabled = True
    db.flush()
    before = demo.snapshot(db)
    repeated = demo.seed(db)
    assert repeated["created"] == 0 and repeated["preserved"] == len(PLAN)
    demo.assert_preserved(before, demo.snapshot(db))

    # Steward views still cover every Issue; suspended people are never impersonated as API callers.
    api = demo.verify_api(db)
    assert api["status"] == "PASS" and api["issue_details"] == len(PLAN)
    skipped_owners = api["disabled_owner_views_not_exercised"]
    skipped_reporters = api["disabled_reporter_views_not_exercised"]
    assert isinstance(skipped_owners, int) and skipped_owners > 0
    assert isinstance(skipped_reporters, int) and skipped_reporters > 0
    assert (
        api["confirmed_owner_views"]
        == sum(item.assigned for item in PLAN) - skipped_owners
    )
    assert (
        api["reporter_views"]
        == sum(not item.automated for item in PLAN) - skipped_reporters
    )
    active_inventory = demo.preflight(db, at, plan)
    # Fresh imports still reject a disabled participant, even though persisted history remains valid.
    with pytest.raises(RuntimeError, match="invalid comment target or author"):
        demo.verify(db, at, active_inventory, strict=True)


def test_complete_original_cohort_can_gain_countries_without_rewriting_history(
    world: tuple[Session, datetime], monkeypatch: pytest.MonkeyPatch
) -> None:
    # A complete older cohort may expand atomically; arbitrary partial histories still cannot be adopted.
    from scripts.reference_data_issues import BASELINE_DISTRIBUTIONS

    db, at = world
    with monkeypatch.context() as legacy:
        legacy.setattr(demo, "build_plan", lambda _keys: PLAN[:60])
        for field, counts in BASELINE_DISTRIBUTIONS.items():
            name = {"subject_type": "SUBJECT", "outcome": "OUTCOME"}.get(
                field, field.upper()
            )
            legacy.setattr(demo, f"EXPECTED_{name}", counts)
        assert demo.seed(db, reference=at)["created"] == 60
    baseline = demo.snapshot(db)
    receipts = {key: event.id for key, (event, _) in demo.manifests(db).items()}
    expanded = demo.seed(db)
    assert expanded["created"] == len(PLAN) - 60
    assert expanded["preserved"] == 60
    assert expanded["total_issues"] == len(PLAN)
    demo.assert_preserved(baseline, demo.snapshot(db))
    assert all(
        demo.manifests(db)[key][0].id == identity for key, identity in receipts.items()
    )
    assert demo.seed(db)["created"] == 0


def test_seed_retains_stage_values_and_failed_review_retry(
    world: tuple[Session, datetime],
) -> None:
    # The historical dialogs must read genuine before/after records rather than current plan values.
    db, at = world
    # A standalone import must not inherit pytest's automatic fixture attribution.
    clear_audit_context(db)
    db.info["audit_strict"] = True
    report = demo.seed(db, reference=at)
    assert report["lifecycle_richness"] == {
        "planning_data": sum(item.assigned for item in PLAN),
        "issues_with_actions": sum(item.actions > 0 for item in PLAN),
        "in_progress_activity": sum(
            item.status in {"IN_PROGRESS", "VERIFICATION", "CLOSED"} for item in PLAN
        ),
        "verification_context": sum(
            item.status in {"VERIFICATION", "CLOSED"} for item in PLAN
        ),
        "resolution_summaries": sum(item.status == "CLOSED" for item in PLAN),
        "linked_history": len(PLAN),
        "meaningful_version_differences": sum(item.status != "NEW" for item in PLAN),
        "failed_verification_retry": 1,
    }
    records = demo.manifests(db)
    inventory = demo.preflight(db, at, demo.build_plan(tuple(d.key for d in DOMAINS)))
    verifiers = {item.domain.id: item.verifier for item in inventory.values()}
    for event, _ in records.values():
        issue = db.get(DataIssue, event.issue_id)
        assert issue is not None
        actor = verifiers[issue.data_domain_id]
        if issue.status not in {"NEW", "TRIAGE"}:
            planned = history.lifecycle_stage(db, actor, issue.id, "TRIAGE")
            assert planned.history is not None
        if issue.status in {"IN_PROGRESS", "VERIFICATION", "CLOSED"}:
            planned = history.lifecycle_stage(db, actor, issue.id, "PLANNED")
            assert planned.history is not None
            fields = {
                field.field: field.value for field in planned.history.captured_fields
            }
            assert fields["remediation_approach"] == issue.remediation_approach
            assert planned.history.current_version is not None
            snapshot = db.get_one(DataIssueRevision, planned.history.current_version.id)
            assert isinstance(snapshot.snapshot, dict)
            assert snapshot.snapshot["owner_id"] != issue.owner_id
            assert 2 <= len(snapshot.snapshot["actions"]) <= 4
            assert all(
                action["status"] == "TODO" for action in snapshot.snapshot["actions"]
            )
            original = history.lifecycle_stage(db, actor, issue.id, "NEW")
            assert (
                original.history is not None
                and original.history.current_version is not None
            )
            snapshot = db.get_one(
                DataIssueRevision, original.history.current_version.id
            )
            assert isinstance(snapshot.snapshot, dict)
            assert snapshot.snapshot["actions"] == []
            assert snapshot.snapshot["remediation_approach"] is None
        if issue.status == "VERIFICATION":
            assert issue.resolution_summary is None
            assert issue.closed_at is None and issue.closed_by is None
    retries = [
        row
        for row in db.scalars(select(DataIssueRevision))
        if isinstance(row.snapshot, dict)
        and row.snapshot.get("verification_result") == "FAILED"
    ]
    assert len(retries) >= 1
    failed = retries[0]
    assert isinstance(failed.snapshot, dict)
    assert failed.status == "IN_PROGRESS"
    assert failed.snapshot["resolution_summary"] is None
    issue = db.get_one(DataIssue, failed.issue_id)
    assert issue.status == "CLOSED" and issue.verification_result == "PASSED"
    actions = list(
        db.scalars(select(DataIssueAction).where(DataIssueAction.issue_id == issue.id))
    )
    assert any(action.created_at >= failed.created_at for action in actions)


def test_seed_versions_are_meaningful_strictly_chronological_and_refined(
    world: tuple[Session, datetime],
) -> None:
    # Every stored business revision must represent a distinct historical decision.
    db, at = world
    demo.seed(db, reference=at)
    planned_refinements = triage_refinements = 0
    for key, (marker, _) in demo.manifests(db).items():
        versions = list(
            db.scalars(
                select(DataIssueRevision)
                .where(DataIssueRevision.issue_id == marker.issue_id)
                .order_by(DataIssueRevision.revision_number)
            )
        )
        assert [row.revision_number for row in versions] == list(
            range(1, len(versions) + 1)
        ), key
        seen_actions: set[int] = set()
        for revision in versions:
            assert isinstance(revision.snapshot, dict)
            state = revision.snapshot
            for action in state["actions"]:
                if action["id"] not in seen_actions:
                    assert action["status"] == "TODO", (key, action["id"])
                    seen_actions.add(action["id"])
                if action["status"] != "DONE":
                    assert action["completed_at"] is None
                    assert action["completion_summary"] is None
            if revision.status in {"NEW", "TRIAGE"}:
                assert state["actions"] == []
                assert state["remediation_approach"] is None
            if revision.status in {"VERIFICATION", "CLOSED"}:
                assert all(
                    action["status"] in {"DONE", "CANCELLED"}
                    for action in state["actions"]
                )
            if revision.status != "CLOSED":
                assert state["closed_at"] is None
                assert state["closed_by"] is None
                assert state["resolution_summary"] is None
        opening = versions[0].snapshot
        assert isinstance(opening, dict)
        if opening["origin"] == "DQ_MONITORING":
            result_ids = {
                row["result_id"] for row in opening["evidence"] if row["result_id"]
            }
            assert len(result_ids) == 1
            assert (
                db.get_one(DataQualityResult, next(iter(result_ids))).outcome == "fail"
            )
            for revision in versions:
                assert isinstance(revision.snapshot, dict)
                assert result_ids <= {
                    row["result_id"]
                    for row in revision.snapshot["evidence"]
                    if row["result_id"]
                }
        for older, newer in zip(versions, versions[1:], strict=False):
            assert older.created_at < newer.created_at, (key, newer.revision_number)
            assert _business_state(older.snapshot) != _business_state(newer.snapshot), (
                key,
                newer.revision_number,
            )
            assert isinstance(older.snapshot, dict)
            assert isinstance(newer.snapshot, dict)
            if older.status == newer.status == "PLANNED":
                refined = (
                    older.snapshot["remediation_approach"]
                    != newer.snapshot["remediation_approach"]
                )
                planned_refinements += refined
                if refined:
                    assert older.snapshot["target_at"] != newer.snapshot["target_at"]
                    before_actions = {
                        row["id"]: row["title"] for row in older.snapshot["actions"]
                    }
                    assert any(
                        before_actions.get(row["id"]) != row["title"]
                        for row in newer.snapshot["actions"]
                        if row["id"] in before_actions
                    )
            if older.status == newer.status == "TRIAGE":
                triage_refinements += (
                    older.snapshot["description"] != newer.snapshot["description"]
                )
    assert planned_refinements == sum(item.assigned for item in PLAN)
    assert triage_refinements == sum(item.status != "NEW" for item in PLAN)


@pytest.mark.parametrize(
    "revision_age",
    [timedelta(0), timedelta(microseconds=250001), timedelta(minutes=5)],
)
@pytest.mark.parametrize(
    "reference_offset",
    [
        timedelta(0),
        timedelta(microseconds=123456),
        timedelta(microseconds=500000),
        timedelta(microseconds=876543),
        timedelta(microseconds=999999),
    ],
)
def test_fresh_published_terms_support_dry_run_and_coherent_issue_history(
    world: tuple[Session, datetime],
    revision_age: timedelta,
    reference_offset: timedelta,
) -> None:
    # A fresh catalogue must be usable immediately without backdating its published definitions.
    db, at = world
    at += reference_offset - timedelta(seconds=1)
    for revision in db.scalars(select(BusinessTermRevision)):
        revision.created_at = at - revision_age
        revision.updated_at = revision.created_at
        revision.published_at = revision.created_at
    db.flush()
    before = demo.snapshot(db)
    assert demo.seed(db, reference=at, dry_run=True)["would_create"] == len(PLAN)
    assert demo.snapshot(db) == before
    assert demo.seed(db, reference=at)["created"] == len(PLAN)
    demo.assert_preserved(before, demo.snapshot(db))
    inventory = demo.preflight(
        db, at, demo.build_plan(tuple(domain.key for domain in DOMAINS))
    )
    assert demo.verify(db, at, inventory, strict=True)["integrity"] == "PASS"
    seeded = demo.snapshot(db)
    assert demo.seed(db, reference=at)["preserved"] == len(PLAN)
    assert demo.snapshot(db) == seeded


def test_missing_prerequisites_and_dry_run_never_insert(
    world: tuple[Session, datetime],
) -> None:
    # Preflight is read-only and missing canonical catalogue content cannot become placeholder objects.
    db, at = world
    before = demo.snapshot(db)
    report = demo.seed(db, reference=at, dry_run=True)
    assert report["would_create"] == len(PLAN)
    assert before == demo.snapshot(db)
    product = db.scalar(select(DataProduct).where(DataProduct.name == PRODUCTS[0].name))
    assert product is not None
    db.delete(product)
    db.flush()
    with pytest.raises(
        RuntimeError,
        match=r"Customer: missing prerequisites: all canonical Products \(found 1; run scripts.seed_domain_data_products\)$",
    ):
        demo.seed(db, reference=at)
    assert db.scalar(select(func.count()).select_from(DataIssue)) == 0


def test_terms_after_reference_time_are_rejected_without_writes(
    world: tuple[Session, datetime],
) -> None:
    # An explicit historical reference cannot claim evidence from definitions that did not yet exist.
    db, at = world
    for revision in db.scalars(select(BusinessTermRevision)):
        revision.created_at = at + timedelta(seconds=1)
    db.flush()
    before = demo.snapshot(db)
    with pytest.raises(
        RuntimeError, match="Customer: missing prerequisites: published Term revisions"
    ):
        demo.seed(db, reference=at, dry_run=True)
    assert demo.snapshot(db) == before


def test_failure_rolls_back_every_child_and_can_be_retried(
    world: tuple[Session, datetime], monkeypatch: pytest.MonkeyPatch
) -> None:
    # A mid-history error rolls back the whole cohort instead of leaving partially linked issues.
    db, at = world
    original = demo.add_actions
    before = demo.snapshot(db)

    def fail_late(session: Session, record: demo.SeededIssue) -> None:
        # Fail after enough records exist to exercise actions, comments, evidence and append-only events.
        original(session, record)
        if record.plan.index == 15:
            raise RuntimeError("deliberate historical import failure")

    monkeypatch.setattr(demo, "add_actions", fail_late)
    with pytest.raises(RuntimeError, match="deliberate"), db.begin_nested():
        demo.seed(db, reference=at)
    assert demo.snapshot(db) == before
    monkeypatch.setattr(demo, "add_actions", original)
    assert demo.seed(db, reference=at)["created"] == len(PLAN)


def test_stale_quality_prerequisites_are_rejected_without_issue_writes(
    world: tuple[Session, datetime],
) -> None:
    db, at = world
    plan = demo.build_plan(tuple(domain.key for domain in DOMAINS))
    inventory = demo.preflight(db, at, plan)
    automated = next(spec for spec in plan if spec.automated)
    asset_id = inventory[automated.domain_key].quality[0].asset.id
    assessment = db.scalar(
        select(DataQualityAssessment).where(
            DataQualityAssessment.asset_id == asset_id,
            DataQualityAssessment.record_status == "current",
        )
    )
    assert assessment is not None
    inconsistent_count = assessment.total_checks + 1
    assessment.total_checks = inconsistent_count
    db.flush()
    with pytest.raises(RuntimeError, match="saved/live Data Quality assessment"):
        demo.seed(db, reference=at)
    assert db.scalar(select(func.count()).select_from(DataIssue)) == 0
    assert assessment.total_checks == inconsistent_count


def test_committed_seed_supports_fresh_reads_concurrency_quality_and_indexing(
    committed_catalogue, mysql_catalogue, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEMANTIC_INDEXING_ENABLED", "true")
    at = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    with SessionLocal() as db:
        seed_catalogue(db, at)
        assert demo.seed(db, reference=at)["created"] == len(PLAN)
        db.commit()

    with SessionLocal() as db:
        inventory = demo.preflight(
            db, at, demo.build_plan(tuple(d.key for d in DOMAINS))
        )
        assert demo.verify(db, at, inventory, strict=True)["integrity"] == "PASS"
        markers = demo.manifests(db)
        ids = {marker.issue_id for marker, _ in markers.values()}
        jobs = list(
            db.scalars(
                select(SemanticIndexJob).where(
                    SemanticIndexJob.entity_type == Entity.DATA_ISSUE
                )
            )
        )
        assert len(jobs) == len(PLAN)
        assert {job.entity_id for job in jobs} == ids
        builder = MarketplaceRepresentationBuilder(WorkerSettings())
        for identity in ids:
            snapshot = builder.build(db, Entity.DATA_ISSUE, identity, set(Kind))
            assert {item.embedding_type for item in snapshot.representations} == set(
                Kind
            )
            assert {item.entity_id for item in snapshot.representations} == {identity}
        assert (
            db.scalar(
                text(
                    "SELECT datetime_precision FROM information_schema.columns "
                    "WHERE table_schema=current_schema() AND table_name='data_issue_revision' "
                    "AND column_name='created_at'"
                )
            )
            == 6
        )
        issue_id = markers["customer.02"][0].issue_id
        issue = db.get_one(DataIssue, issue_id)
        assert issue.status == "PLANNED"
        actor_id = inventory["customer"].verifier.id
        reviewed = issue.row_version
        original_revisions = list(
            db.scalars(
                select(DataIssueRevision)
                .where(DataIssueRevision.issue_id == issue_id)
                .order_by(DataIssueRevision.revision_number)
            )
        )
        saved_history = [(row.id, row.snapshot) for row in original_revisions]
        check = inventory["customer"].quality[0].check
        check_id, asset_id = check.id, check.asset_id

    with SessionLocal() as db:
        issue_service.edit_issue(
            db,
            db.get_one(User, actor_id),
            issue_id,
            reviewed,
            IssuePatch(expected_version=reviewed, title="Reviewed customer scope"),
        )
    with SessionLocal() as db:
        with pytest.raises(HTTPException) as conflict:
            issue_service.edit_issue(
                db,
                db.get_one(User, actor_id),
                issue_id,
                reviewed,
                IssuePatch(expected_version=reviewed, title="Stale customer scope"),
            )
        assert conflict.value.status_code == 409
    with SessionLocal() as db:
        revisions = list(
            db.scalars(
                select(DataIssueRevision)
                .where(DataIssueRevision.issue_id == issue_id)
                .order_by(DataIssueRevision.revision_number)
            )
        )
        assert len(revisions) == len(saved_history) + 1
        assert [(row.id, row.snapshot) for row in revisions[:-1]] == saved_history
        assert db.get_one(DataIssue, issue_id).title == "Reviewed customer scope"
        assert (
            "Reviewed customer scope"
            in builder.build(db, Entity.DATA_ISSUE, issue_id, {Kind.CORE})
            .representations[0]
            .text
        )

    for status, total in (("inactive", 0), ("active", 1)):
        with SessionLocal() as db:
            quality_service.update_check(
                db,
                db.get_one(User, actor_id),
                check_id,
                DataQualityCheckUpdate.model_validate({"status": status}),
            )
        with SessionLocal() as db:
            live = load_asset_qualities(db, [asset_id])[asset_id]
            saved = db.scalar(
                select(DataQualityAssessment).where(
                    DataQualityAssessment.asset_id == asset_id,
                    DataQualityAssessment.record_status == "current",
                )
            )
            assert saved is not None and saved.total_checks == total
            assert all(
                getattr(saved, field) == getattr(live, field)
                for field in ASSESSMENT_FIELDS
            )

    with SessionLocal() as db:
        before = demo.snapshot(db)
        jobs_before = db.scalar(
            select(func.count())
            .select_from(SemanticIndexJob)
            .where(SemanticIndexJob.entity_type == Entity.DATA_ISSUE)
        )
        # The issue edit and related quality changes can refresh several issue representations.
        assert jobs_before is not None and jobs_before > len(PLAN)
        assert demo.seed(db)["preserved"] == len(PLAN)
        assert demo.snapshot(db) == before
        db.commit()
    with SessionLocal() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(SemanticIndexJob)
                .where(SemanticIndexJob.entity_type == Entity.DATA_ISSUE)
            )
            == jobs_before
        )
    # The baseline refuses to remove protections or immutable issue history from a populated catalogue.
    with pytest.raises(RuntimeError, match="Cannot downgrade the baseline while"):
        command.downgrade(mysql_catalogue[1], "pg_0003_relationship_constraints")
    with SessionLocal() as db:
        assert demo.snapshot(db) == before

    settings = WorkerSettings(indexing_enabled=True, worker_id="seed-current-test")
    embedding, stores = FakeEmbeddingService(), FakeVectorStores()
    processor = SemanticIndexJobProcessor(
        SessionLocal, committed_catalogue, settings, embedding, stores, builder
    )
    with SessionLocal() as db, db.begin():
        configuration = semantic_repository.create_model_configuration(
            db,
            model_id="test/fake",
            model_revision="fake-v1",
            model_path="test-only",
            embedding_dimensions=8,
            distance_metric=SemanticDistanceMetric.COSINE,
            provider="fake",
        )
        semantic_repository.activate_model_configuration(db, configuration.id)
        claimed = semantic_repository.claim_next_jobs(
            db, claimed_by=settings.worker_id, batch_size=jobs_before
        )
        job_ids = [job.id for job in claimed]
        assert len(job_ids) == jobs_before
        assert {job.entity_type for job in claimed} == {Entity.DATA_ISSUE}
        assert {job.entity_id for job in claimed} == ids

    async def process_current_issues() -> None:
        try:
            for identity in job_ids:
                await processor.process(identity)
        finally:
            await stores.close()

    asyncio.run(process_current_issues())
    with SessionLocal() as db:
        records = list(db.scalars(select(SemanticIndexRecord)))
        expected_representations = len(ids) * len(Kind)
        assert len(records) == expected_representations
        assert {row.entity_id for row in records} == ids
        assert all(
            row.entity_type == Entity.DATA_ISSUE
            and row.status == SemanticIndexRecordStatus.INDEXED
            for row in records
        )
        assert (
            len(
                {
                    (
                        row.entity_id,
                        row.embedding_type,
                        row.model_id,
                        row.model_revision,
                    )
                    for row in records
                }
            )
            == expected_representations
        )
        assert all(
            row.status == SemanticIndexJobStatus.COMPLETED
            for row in db.scalars(select(SemanticIndexJob))
        )
        for identity in ids:
            current = {
                row.embedding_type: row.content_hash
                for row in builder.build(
                    db, Entity.DATA_ISSUE, identity, set(Kind)
                ).representations
            }
            assert {
                row.embedding_type: row.content_hash
                for row in records
                if row.entity_id == identity
            } == current
        assert any(
            row.entity_id == issue_id
            and row.embedding_type == Kind.CORE
            and "Reviewed customer scope" in row.embedded_text
            for row in records
        )
    assert (
        sum(len(store.records) for store in stores.stores.values())
        == expected_representations
    )
