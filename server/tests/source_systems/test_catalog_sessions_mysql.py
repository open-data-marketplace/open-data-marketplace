"""Durable editor isolation, retry receipts and conflict-free commits on real isolated PostgreSQL."""

from datetime import UTC, datetime
from multiprocessing import get_context
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.source_systems import catalog_editor_service as editor
from app.source_systems import catalog_service as service
from app.source_systems.catalog_schemas import (
    CatalogEditorContent,
    CatalogEditorUpdate,
    CatalogOperation,
    CatalogRuleInput,
)
from app.source_systems.catalog_session_model import (
    CatalogMutationReceipt,
)
from app.source_systems.scan_model import (
    DiscoveredContainer,
    ScanDomainRule,
    ScanScopeRule,
)
from app.source_systems.scan_schemas import PolicyInput
from app.source_systems.scan_service import get_policy, preview, publish, save_draft
from app.users.model import User
from tests.conftest import isolated_catalogue
from tests.source_systems.test_catalog_resolution_mysql import catalogs as catalogs
from tests.source_systems.test_catalog_resolution_mysql import listing, save
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.fixture(scope="module")
def mysql_catalogue():
    # Each module owns its database; development inventory and unrelated fixtures are never reset.
    with isolated_catalogue("_sessions_" + uuid4().hex[:7] + "_test") as catalogue:
        yield catalogue


def rule(name="Customer", pattern="customer_*", domain_id=1):
    # Tests always replace the domain with a real ID from their isolated fixture.
    return CatalogRuleInput(
        name=name,
        action="include",
        match="glob",
        expression=pattern,
        domain_kind="domain",
        domain_id=domain_id,
    )


def count(db, model, policy):
    # Count persisted physical records independently of UI responses.
    return db.scalar(
        select(func.count()).select_from(model).where(model.policy_id == policy)
    )


def draft_input(record):
    # Read IDs are attribution, not author input for replacing a policy draft.
    value = record.model_dump(include=set(PolicyInput.model_fields))
    value["scope_rules"] = [
        rule.model_dump(exclude={"id"}) for rule in record.scope_rules
    ]
    value["domain_rules"] = [
        rule.model_dump(exclude={"id"}) for rule in record.domain_rules
    ]
    return PolicyInput.model_validate(value)


def test_private_incomplete_editor_survives_new_session_and_is_not_executable(
    world, catalogs
):
    db, factory, actor, source, _ = world
    baseline = listing(world, catalogs).counts
    content = CatalogEditorContent(
        name="Unfinished", expression="customer_[", domain=""
    )
    saved = editor.save(
        db,
        actor,
        source.id,
        catalogs.id,
        CatalogEditorUpdate(
            revision=0, base_policy_revision=catalogs.revision, content=content
        ),
    )
    assert saved.revision == 1 and saved.content == content
    assert listing(world, catalogs).counts == baseline
    assert (
        count(db, ScanScopeRule, catalogs.id)
        == count(db, ScanDomainRule, catalogs.id)
        == 0
    )
    with factory() as fresh:
        restored = editor.get(
            fresh, fresh.get_one(User, actor.id), source.id, catalogs.id
        )
        assert restored == saved
    other = User(username=uuid4().hex, email="", password="unused", role="admin")
    db.add(other)
    db.commit()
    assert editor.get(db, other, source.id, catalogs.id).content is None
    assert editor.get(db, actor, source.id, catalogs.id).content == content
    discarded = editor.save(
        db,
        actor,
        source.id,
        catalogs.id,
        CatalogEditorUpdate(
            revision=1, base_policy_revision=catalogs.revision, content=None
        ),
    )
    assert discarded.content is None and discarded.revision == 2


def test_editor_retries_are_idempotent_and_stale_tabs_cannot_overwrite(world, catalogs):
    db, _, actor, source, _ = world
    request = CatalogEditorUpdate(
        revision=0,
        base_policy_revision=1,
        content=CatalogEditorContent(name="First tab"),
    )
    first = editor.save(db, actor, source.id, catalogs.id, request)
    assert editor.save(db, actor, source.id, catalogs.id, request) == first
    with pytest.raises(HTTPException) as rejected:
        editor.save(
            db,
            actor,
            source.id,
            catalogs.id,
            request.model_copy(
                update={"content": CatalogEditorContent(name="Stale tab")}
            ),
        )
    detail: object = rejected.value.detail
    assert isinstance(detail, dict)
    assert detail.get("code") == "editor_draft_stale"
    assert rejected.value.status_code == 409
    db.rollback()
    restored = editor.get(db, actor, source.id, catalogs.id)
    assert restored.content is not None and restored.content.name == "First tab"


@pytest.mark.parametrize("explicit_request_id", [False, True])
def test_lost_commit_response_replays_same_rule_ids_and_atomic_editor_clear(
    world, catalogs, explicit_request_id
):
    db, _, actor, source, domains = world
    saved_editor = editor.save(
        db,
        actor,
        source.id,
        catalogs.id,
        CatalogEditorUpdate(
            revision=0,
            base_policy_revision=1,
            content=CatalogEditorContent(
                name="Customer", expression="customer_*", domain=str(domains[0].id)
            ),
        ),
    )
    operation = CatalogOperation(
        revision=1,
        operation="upsert",
        rule=rule(domain_id=domains[0].id),
        request_id=uuid4() if explicit_request_id else None,
        editor_revision=saved_editor.revision,
    )
    committed = service.save_operation(db, actor, source.id, catalogs.id, operation)
    ids = (
        [r.id for r in committed.policy.scope_rules],
        [r.id for r in committed.policy.domain_rules],
    )
    replayed = service.save_operation(db, actor, source.id, catalogs.id, operation)
    assert replayed.model_dump(mode="json") == committed.model_dump(mode="json")
    assert ids == (
        [r.id for r in replayed.policy.scope_rules],
        [r.id for r in replayed.policy.domain_rules],
    )
    assert count(db, CatalogMutationReceipt, catalogs.id) == 1
    assert (
        count(db, ScanScopeRule, catalogs.id)
        == count(db, ScanDomainRule, catalogs.id)
        == 1
    )
    assert editor.get(db, actor, source.id, catalogs.id).content is None
    assert (
        editor.get(db, actor, source.id, catalogs.id).revision
        == saved_editor.revision + 1
    )
    # Reusing a request ID for different content is rejected rather than replaying the wrong result.
    with pytest.raises(HTTPException):
        service.save_operation(
            db,
            actor,
            source.id,
            catalogs.id,
            operation.model_copy(
                update={"rule": rule("Different", domain_id=domains[0].id)}
            ),
        )
    db.rollback()


def test_conflicting_pattern_preview_and_direct_api_service_leave_database_unchanged(
    world, catalogs
):
    db, _, actor, source, domains = world
    now = datetime.now(UTC).replace(tzinfo=None)
    identity = f"unity_catalog://{source.code}/customer_data"
    db.add(
        DiscoveredContainer(
            source_system_id=source.id,
            kind="catalog",
            name="customer_data",
            canonical_identity=identity,
            qualified_name=identity,
            first_seen_at=now,
            last_seen_at=now,
        )
    )
    db.commit()
    first = save(world, catalogs, rule(domain_id=domains[0].id))
    before = listing(world, first.policy)
    operation = CatalogOperation(
        revision=first.policy.revision,
        operation="upsert",
        rule=rule("Contradiction", "customer_data*", domains[1].id),
    )
    checked = service.preview_operation(
        db, actor, source.id, catalogs.id, operation, 0, 10
    )
    assert not checked.valid and checked.validation[0].example_catalogs == [
        "customer_data"
    ]
    with pytest.raises(HTTPException) as rejected:
        service.save_operation(db, actor, source.id, catalogs.id, operation)
    detail: object = rejected.value.detail
    assert isinstance(detail, dict)
    assert detail.get("code") == "catalog_rule_conflict"
    assert rejected.value.status_code == 409
    db.rollback()
    after = listing(world, first.policy)
    assert (
        after.counts == before.counts and after.policy.revision == first.policy.revision
    )
    assert len(after.rules) == 1


def test_future_pattern_conflicts_and_nonoverlapping_rules(world, catalogs):
    db, _, actor, source, domains = world
    first = save(world, catalogs, rule(domain_id=domains[0].id))
    operation = CatalogOperation(
        revision=first.policy.revision,
        operation="upsert",
        rule=rule("Future contradiction", "customer_data*", domains[1].id),
    )
    checked = service.preview_operation(
        db, actor, source.id, catalogs.id, operation, 0, 10
    )
    assert (
        checked.matching == 0
        and not checked.valid
        and checked.validation[0].possible_name == "customer_data"
    )
    with pytest.raises(HTTPException):
        service.save_operation(db, actor, source.id, catalogs.id, operation)
    db.rollback()
    second = save(
        world, first.policy, rule("Different namespace", "cus_*", domains[1].id)
    )
    assert len(listing(world, second.policy).rules) == 2
    # Equal assignments are still distinct overlapping catalog rules.
    compatible = CatalogOperation(
        revision=second.policy.revision,
        operation="upsert",
        rule=rule("Same assignment", "customer_data*", domains[0].id),
    )
    assert not service.preview_operation(
        db, actor, source.id, catalogs.id, compatible, 0, 10
    ).valid
    with pytest.raises(HTTPException):
        service.save_operation(db, actor, source.id, catalogs.id, compatible)
    db.rollback()
    assert len(listing(world, second.policy).rules) == 2


def test_exact_bulk_update_and_whole_draft_paths_cannot_bypass_conflicts(
    world, catalogs
):
    db, _, actor, source, domains = world
    first = save(world, catalogs, rule("Existing", "catalog_*", domains[0].id))
    key = listing(world, first.policy).rules[0].key
    exact = listing(world, first.policy, "included").items[0]
    for candidate in (
        rule("Exact", exact.name, domains[1].id).model_copy(update={"match": "exact"}),
        CatalogRuleInput(
            name="Bulk",
            action="include",
            container_ids=[exact.id],
            domain_kind="domain",
            domain_id=domains[1].id,
        ),
    ):
        with pytest.raises(HTTPException):
            save(world, first.policy, candidate)
        db.rollback()
    second = save(
        world, first.policy, rule("Non-overlapping", "customer_*", domains[1].id)
    )
    other = next(r for r in listing(world, second.policy).rules if r.key != key)
    with pytest.raises(HTTPException):
        service.save_operation(
            db,
            actor,
            source.id,
            catalogs.id,
            CatalogOperation(
                revision=second.policy.revision,
                operation="upsert",
                key=other.key,
                rule=rule("Changed overlap", "catalog_0*", domains[1].id),
            ),
        )
    db.rollback()
    unsafe = draft_input(second.policy)
    unsafe.domain_rules[1].pattern = unsafe.scope_rules[1].pattern = "catalog_0*"
    with pytest.raises(HTTPException):
        save_draft(db, actor, source.id, unsafe, catalogs.id, second.policy.revision)
    db.rollback()
    assert len(listing(world, second.policy).rules) == 2


@pytest.mark.parametrize("kind", ["enterprise_shared", "unassigned"])
def test_shared_unassigned_conflicts_and_mandatory_exclusion(world, catalogs, kind):
    db, _, actor, source, domains = world
    first = save(world, catalogs, rule("Domain", "catalog_*", domains[0].id))
    conflicting = CatalogRuleInput(
        name="Null outcome",
        action="include",
        match="glob",
        expression="catalog_0*",
        domain_kind=kind,
    )
    with pytest.raises(HTTPException):
        save(world, first.policy, conflicting)
    db.rollback()
    with pytest.raises(HTTPException) as overlap:
        save(
            world,
            first.policy,
            CatalogRuleInput(
                name="Platform lock",
                action="exclude",
                match="glob",
                expression="catalog_*",
            ),
        )
    assert overlap.value.status_code == 409
    db.rollback()
    assert listing(world, first.policy).counts.included == 205
    assert len(listing(world, first.policy).rules) == 1


def _competing_writer(
    url, actor_id, source_id, policy_id, domain_id, pattern, barrier, results
):
    # Independent processes exercise the actual database lock rather than a Python-local coordinator.
    engine = create_engine(url)
    try:
        with Session(engine, expire_on_commit=False) as db:
            actor = db.get_one(User, actor_id)
            baseline = get_policy(db, source_id, policy_id)
            revision = baseline.revision
            barrier.wait(timeout=30)
            try:
                saved = service.save_operation(
                    db,
                    actor,
                    source_id,
                    policy_id,
                    CatalogOperation(
                        revision=revision,
                        operation="upsert",
                        rule=rule("Concurrent", pattern, domain_id),
                    ),
                )
                results.put(("saved", saved.policy.revision))
            except HTTPException as error:
                db.rollback()
                results.put(("rejected", error.status_code))
    finally:
        engine.dispose()


def test_simultaneous_conflicting_processes_commit_at_most_one(world, catalogs):
    db, factory, actor, source, domains = world
    actor_id, source_id, policy_id = actor.id, source.id, catalogs.id
    url = factory.kw["bind"].url.render_as_string(hide_password=False)
    ctx = get_context("spawn")
    barrier, results = ctx.Barrier(2), ctx.Queue()
    processes = [
        ctx.Process(
            target=_competing_writer,
            args=(
                url,
                actor_id,
                source_id,
                policy_id,
                domains[i].id,
                pattern,
                barrier,
                results,
            ),
        )
        for i, pattern in enumerate(("customer_*", "customer_data*"))
    ]
    db.rollback()
    try:
        for process in processes:
            process.start()
        outcomes = [results.get(timeout=60) for _ in processes]
        for process in processes:
            process.join(timeout=10)
            assert process.exitcode == 0
        assert sorted(item[0] for item in outcomes) == ["rejected", "saved"]
        assert len(listing(world, get_policy(db, source_id, policy_id)).rules) == 1
    finally:
        for process in processes:
            if process.is_alive():
                process.kill()
                process.join(timeout=5)


def test_unchanged_rules_keep_ids_and_saved_drafts_do_not_change_scan_snapshot(
    world, catalogs
):
    db, _, actor, source, domains = world
    first = save(world, catalogs, rule("Existing", "catalog_0*", domains[0].id))
    ids = (first.policy.scope_rules[0].id, first.policy.domain_rules[0].id)
    record = get_policy(db, source.id, catalogs.id)
    active = publish(
        db, actor, source.id, record.id, preview(db, source, record).token, False
    )
    data = draft_input(active)
    draft = save_draft(db, actor, source.id, data)
    from app.source_systems.jobs import enqueue_source_sync

    run = enqueue_source_sync(source, db)
    db.commit()
    changed = save(world, draft, rule("New", "customer_*", domains[1].id))
    db.refresh(source)
    assert run.scan_policy_id == source.active_scan_policy_id == active.id
    assert changed.policy.status == "draft" and changed.policy.id != active.id
    # The original published pair's physical identities remain intact through intermediate saves.
    assert (active.scope_rules[0].id, active.domain_rules[0].id) == ids


def test_publication_revalidates_legacy_conflicts_and_editor_authorization(
    world, catalogs
):
    db, _, actor, source, domains = world
    first = save(world, catalogs, rule("Original", "catalog_*", domains[0].id))
    # Seed an existing legacy conflict directly in an isolated test fixture, not through a production bypass.
    db.add(
        ScanDomainRule(
            policy_id=catalogs.id,
            source_system_id=source.id,
            name="Legacy contradictory rule",
            kind="catalog",
            match="glob",
            pattern="catalog_0*",
            action="domain",
            domain_id=domains[1].id,
            enabled=True,
        )
    )
    db.commit()
    record = get_policy(db, source.id, catalogs.id)
    review = preview(db, source, record)
    assert any(issue.blocking for issue in review.validation)
    with pytest.raises(HTTPException):
        publish(db, actor, source.id, record.id, review.token, False)
    db.rollback()
    assert listing(world, first.policy, "conflicts").counts.conflicts > 0
    guest = User(username=uuid4().hex, email="", password="unused", role="guest")
    db.add(guest)
    db.commit()
    for access in (
        lambda: editor.get(db, guest, source.id, catalogs.id),
        lambda: editor.save(
            db,
            guest,
            source.id,
            catalogs.id,
            CatalogEditorUpdate(revision=0, base_policy_revision=1),
        ),
    ):
        with pytest.raises(HTTPException) as denied:
            access()
        assert denied.value.status_code == 403
        assert "Legacy contradictory rule" not in str(denied.value.detail)


def test_direct_future_exclusion_publication_rejects_overlap_atomically(
    world, catalogs
):
    db, _, actor, source, _ = world
    first = save(
        world,
        catalogs,
        CatalogRuleInput(
            name="Future banking",
            action="exclude",
            match="glob",
            expression="banking_*",
        ),
    )
    db.add(
        ScanScopeRule(
            policy_id=catalogs.id,
            source_system_id=source.id,
            name="Future tests",
            kind="catalog",
            match="glob",
            pattern="banking_test_*",
            action="exclude",
            enabled=True,
            logical_key=str(uuid4()),
        )
    )
    db.commit()
    record = get_policy(db, source.id, catalogs.id)
    before_ids = list(
        db.scalars(select(ScanScopeRule.id).where(ScanScopeRule.policy_id == record.id))
    )
    review = preview(db, source, record)
    assert review.conflicts == 0 and any(issue.blocking for issue in review.validation)
    before_active = source.active_scan_policy_id
    with pytest.raises(HTTPException) as overlap:
        publish(db, actor, source.id, record.id, review.token, False)
    assert overlap.value.status_code == 409
    db.rollback()
    db.refresh(source)
    assert source.active_scan_policy_id == before_active
    assert get_policy(db, source.id, record.id).status == "draft"
    assert (
        list(
            db.scalars(
                select(ScanScopeRule.id).where(ScanScopeRule.policy_id == record.id)
            )
        )
        == before_ids
    )
    assert len(listing(world, first.policy).rules) == 2


def test_failed_editor_precondition_rolls_back_both_rule_halves(world, catalogs):
    # A late editor revision failure occurs after rule flushing and must still roll back the entire mutation.
    db, _, actor, source, domains = world
    original = editor.save(
        db,
        actor,
        source.id,
        catalogs.id,
        CatalogEditorUpdate(
            revision=0,
            base_policy_revision=1,
            content=CatalogEditorContent(name="Keep my text"),
        ),
    )
    with pytest.raises(HTTPException):
        service.save_operation(
            db,
            actor,
            source.id,
            catalogs.id,
            CatalogOperation(
                revision=1,
                operation="upsert",
                rule=rule(domain_id=domains[0].id),
                editor_revision=0,
            ),
        )
    db.rollback()
    assert (
        count(db, ScanScopeRule, catalogs.id)
        == count(db, ScanDomainRule, catalogs.id)
        == 0
    )
    assert count(db, CatalogMutationReceipt, catalogs.id) == 0
    assert get_policy(db, source.id, catalogs.id).revision == 1
    assert editor.get(db, actor, source.id, catalogs.id) == original


def test_entire_candidate_rejects_retained_conflict_without_policy_writes(
    world, catalogs
):
    # A formerly stored unsafe pair blocks even an unrelated proposed rule; no grandfathered exemption remains.
    from app.source_systems.scan_schemas import DomainRuleInput, ScopeRuleInput

    db, _, actor, source, domains = world
    first = save(world, catalogs, rule("Banking broad", "banking_te*", domains[0].id))
    key = str(uuid4())
    for model, value in (
        (
            ScanScopeRule,
            ScopeRuleInput(
                name="Retained conflict",
                kind="catalog",
                match="glob",
                pattern="banking_test_*",
                action="include",
                logical_key=key,
            ),
        ),
        (
            ScanDomainRule,
            DomainRuleInput(
                name="Retained conflict",
                kind="catalog",
                match="glob",
                pattern="banking_test_*",
                action="domain",
                domain_id=domains[1].id,
                logical_key=key,
            ),
        ),
    ):
        db.add(
            model(
                source_system_id=source.id, policy_id=catalogs.id, **value.model_dump()
            )
        )
    db.commit()
    before = listing(world, first.policy)
    candidate = CatalogOperation(
        revision=first.policy.revision,
        operation="upsert",
        rule=rule("Unrelated", "finance_*", domains[0].id),
    )
    checked = service.preview_operation(
        db, actor, source.id, catalogs.id, candidate, 0, 10
    )
    assert not checked.valid
    with pytest.raises(HTTPException) as blocked:
        service.save_operation(db, actor, source.id, catalogs.id, candidate)
    assert blocked.value.status_code == 409
    detail: object = blocked.value.detail
    assert isinstance(detail, dict)
    from pydantic import TypeAdapter

    from app.source_systems.scan_schemas import CatalogConflict

    issue = TypeAdapter(list[CatalogConflict]).validate_python(detail.get("issues"))[0]
    assert {item.name for item in issue.rules} == {
        "Banking broad",
        "Retained conflict",
    }
    db.rollback()
    assert listing(world, get_policy(db, source.id, catalogs.id)).rules == before.rules
    assert get_policy(db, source.id, catalogs.id).revision == first.policy.revision


def test_enabling_conflicting_rule_is_validated_on_whole_policy_write(world, catalogs):
    # Disabled entries retain their fields but enabling one must pass the same conflict service.
    from app.source_systems.scan_schemas import DomainRuleInput, ScopeRuleInput

    db, _, actor, source, domains = world
    first = save(world, catalogs, rule("Enabled", "banking_te*", domains[0].id))
    data = draft_input(first.policy)
    key = str(uuid4())
    data.scope_rules.append(
        ScopeRuleInput(
            name="Disabled",
            kind="catalog",
            match="glob",
            pattern="banking_test_*",
            action="include",
            logical_key=key,
            enabled=False,
        )
    )
    data.domain_rules.append(
        DomainRuleInput(
            name="Disabled",
            kind="catalog",
            match="glob",
            pattern="banking_test_*",
            action="domain",
            domain_id=domains[1].id,
            logical_key=key,
            enabled=False,
        )
    )
    saved = save_draft(db, actor, source.id, data, catalogs.id, first.policy.revision)
    data.scope_rules[-1].enabled = data.domain_rules[-1].enabled = True
    with pytest.raises(HTTPException) as blocked:
        save_draft(db, actor, source.id, data, catalogs.id, saved.revision)
    assert blocked.value.status_code == 409
    db.rollback()
    retained = get_policy(db, source.id, catalogs.id)
    assert retained.revision == saved.revision
    assert not db.scalar(
        select(ScanDomainRule.enabled).where(
            ScanDomainRule.policy_id == retained.id, ScanDomainRule.logical_key == key
        )
    )


def test_disjoint_future_rule_edit_and_stale_validation_are_atomic(world, catalogs):
    # An edit replaces its own stable key rather than conflicting with its previous saved pattern.
    db, _, actor, source, domains = world
    first = save(world, catalogs, rule("Banking", "banking_prod_*", domains[0].id))
    second = save(
        world, first.policy, rule("Banking tests", "banking_test_*", domains[0].id)
    )
    assert not second.impact.validation
    key = next(
        item.key
        for item in listing(world, second.policy).rules
        if item.name == "Banking tests"
    )
    edit = CatalogOperation(
        revision=second.policy.revision,
        operation="upsert",
        key=key,
        rule=rule("Edited tests", "banking_test_pay*", domains[0].id),
    )
    assert service.preview_operation(
        db, actor, source.id, catalogs.id, edit, 0, 10
    ).valid
    third = save(world, second.policy, rule("Finance", "finance_*", domains[1].id))
    with pytest.raises(HTTPException) as stale:
        service.save_operation(db, actor, source.id, catalogs.id, edit)
    assert stale.value.status_code == 409
    db.rollback()
    edit.revision = third.policy.revision
    fourth = service.save_operation(db, actor, source.id, catalogs.id, edit)
    rules = listing(world, fourth.policy).rules
    assert (
        len(rules) == 3
        and next(item for item in rules if item.key == key).name == "Edited tests"
    )
