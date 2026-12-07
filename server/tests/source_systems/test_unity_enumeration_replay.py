"""Excluded receipt groups retain exact PostgreSQL completeness and recovery evidence."""

import json
import logging
import os
import shutil
from copy import deepcopy
from pathlib import Path
from time import perf_counter
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import event, func, select, text
from sqlalchemy.orm import Session

from app.audit.model import AuditRecord
from app.connectors.errors import ConnectorDiscoveryError
from app.source_systems import sync_service
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput, ScopeRuleInput
from app.unity_catalog.sync.enumeration_replay import compatible
from app.unity_catalog.sync.staging_model import (
    StagedDiscovery,
    StagedFinalizationReceipt,
    StagedPopulation,
)
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import apply, draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_application_tuning import batch_metrics
from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover
from tests.source_systems.test_unity_scan_benchmark_mysql import (
    inventory,
    measured_scan,
)


@pytest.fixture(autouse=True)
def staged(monkeypatch):
    # Only isolated fixture sources opt in; production defaults and protected baselines stay unchanged.
    for key, value in {
        "SYNC_UNITY_DISCOVERY_MODE": "staged",
        "UNITY_STAGING_COMPARISON_MODE": "verify",
        "UNITY_STAGING_APPLICATION_MODE": "bulk",
        "UNITY_STAGING_ENUMERATION_REPLAY_COUNT": "100",
        "UNITY_STAGING_ENUMERATION_REPLAY_EXCLUDED_CATALOGS": "true",
        "UNITY_STAGING_PROVIDER_REQUESTS_PER_SECOND": "25",
    }.items():
        monkeypatch.setenv(key, value)


def sparse(world, remote, excluded=24):
    # Genuine paged HTTP responses reproduce many outside-scope catalogs without mutating the local provider.
    remote["catalogs"] = [
        "main",
        "secondary",
        *[f"outside_{i:04}" for i in range(excluded)],
    ]

    def root(handler):
        # Fixed-size catalog pages isolate replay cost from thousands of deliberately tiny HTTP pages.
        parsed = urlsplit(handler.path)
        if not parsed.path.endswith("/catalogs"):
            return False
        remote["requests"].append(handler.path)
        start = int(parse_qs(parsed.query).get("page_token", ["0"])[0])
        names = remote["catalogs"]
        payload: dict[str, object] = {
            "catalogs": [
                {"name": n, "id": n + "-catalog"} for n in names[start : start + 100]
            ]
        }
        if start + 100 < len(names):
            payload["next_page_token"] = str(start + 100)
        handler.send_response(200)
        handler.send_header("Content-Type", "application/json")
        handler.end_headers()
        handler.wfile.write(json.dumps(payload).encode())
        return True

    remote["respond"] = root
    apply(
        world,
        draft(
            world,
            PolicyInput(
                default_scan_action="exclude",
                scope_rules=[
                    ScopeRuleInput(
                        name=n,
                        logical_key="12345678-1234-1234-1234-123456789012"
                        if n == "main"
                        else "12345678-1234-1234-1234-123456789013",
                        kind="catalog",
                        match="exact",
                        pattern=n,
                        action="include",
                    )
                    for n in ("main", "secondary")
                ],
                domain_rules=[
                    DomainRuleInput(
                        name=n,
                        kind="catalog",
                        match="exact",
                        pattern=n,
                        action="domain",
                        domain_id=world[4][0].id,
                        logical_key="12345678-1234-1234-1234-123456789012"
                        if n == "main"
                        else "12345678-1234-1234-1234-123456789013",
                    )
                    for n in ("main", "secondary")
                ],
            ),
        ),
    )


def exact(world):
    # Compare all semantic fields, IDs and timestamps; only documented observation/evaluation clocks may advance.
    db = world[0]
    result: dict[str, object] = {"inventory": inventory(world)}
    for key, sql in {
        "assets": "SELECT to_jsonb(a)-'last_seen_at'-'assignment_resolved_at' FROM asset a WHERE source_system_id=:source ORDER BY id LIMIT 2001",
        "attributes": "SELECT to_jsonb(v) FROM asset_attribute_value v JOIN asset a ON a.id=v.asset_id WHERE a.source_system_id=:source ORDER BY v.id LIMIT 2001",
        "relationships": "SELECT to_jsonb(r) FROM asset_relationship r JOIN asset a ON a.id=r.source_asset_id WHERE a.source_system_id=:source ORDER BY r.id LIMIT 2001",
    }.items():
        rows = list(db.scalars(text(sql), {"source": world[3].id}))
        assert len(rows) < 2001
        result[key] = rows
    return result


def withheld_set(world, run_id):
    # Compare exact excluded/ambiguous identities and reasons, not just classification totals.
    return [
        list(row)
        for row in world[0].execute(
            text(
                "SELECT o.identity_key,o.locator,ch.reason FROM source_staged_change ch "
                "JOIN source_staged_observation o ON o.id=ch.observation_id "
                'WHERE ch.run_id=:run AND ch.category=\'withheld\' ORDER BY o.identity_key COLLATE "C",o.locator COLLATE "C" LIMIT 2001'
            ),
            {"run": run_id},
        )
    ]


def receipt_set(world, run_id):
    # Every accepted population retains its own exact receipt, epoch and state after atomic grouping.
    db = world[0]
    populations = list(
        db.scalars(select(StagedPopulation).where(StagedPopulation.run_id == run_id))
    )
    receipts = list(
        db.scalars(
            select(StagedFinalizationReceipt).where(
                StagedFinalizationReceipt.run_id == run_id,
                StagedFinalizationReceipt.stage == "application_enumeration",
            )
        )
    )
    assert len(receipts) == len(populations)
    assert {
        (r.epoch, r.payload["population_id"], r.payload["status"]) for r in receipts
    } == {(p.epoch, p.id, p.status) for p in populations}
    assert len({r.key for r in receipts}) == len(receipts)
    return len(populations)


def test_excluded_catalog_groups_reduce_transactions_and_preserve_exact_state(
    world, monkeypatch, caplog
):
    # The previous 100-unit setting alone cannot group excluded catalogs with different names.
    caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
    with provider(world) as remote:
        sparse(world, remote)
        monkeypatch.setenv(
            "UNITY_STAGING_ENUMERATION_REPLAY_EXCLUDED_CATALOGS", "false"
        )
        original = scan(world)
        assert original.status == "succeeded"
        expected = exact(world)
        audit = world[0].scalar(select(func.count()).select_from(AuditRecord))
        monkeypatch.setenv("UNITY_STAGING_ENUMERATION_REPLAY_EXCLUDED_CATALOGS", "true")
        grouped = scan(world)
        assert grouped.status == "succeeded", grouped.error_code
        assert exact(world) == expected
        assert receipt_set(world, original.id) == receipt_set(world, grouped.id)
        one = batch_metrics(caplog, original.id)["enumeration"]
        many = batch_metrics(caplog, grouped.id)["enumeration"]
        assert many["transactions"] < one["transactions"]
        assert many["populations"] == one["populations"]
        assert many["max_populations"] == 24
        assert many["rows"] == 0
        assert many["max_seconds"] <= 2.5
        assert (
            sum(
                count
                for bound, count in many["duration_buckets"].items()
                if bound != "over" and float(bound) <= 1.5
            )
            >= 0.95 * many["transactions"]
        )
        assert (
            grouped.assets_created
            == grouped.assets_updated
            == grouped.assets_marked_missing
            == 0
        )
        assert all(not a.name.startswith("outside_") for a in assets(world))
        assert world[0].scalar(select(func.count()).select_from(AuditRecord)) == audit


def test_catalog_boundary_exceptions_are_narrow():
    # Exclusion grants no new authority; complete, failed, column, different-input or withheld work cannot cross catalogs.
    base = dict(
        run_id=1,
        epoch=1,
        operation="schemas",
        status="excluded",
        diagnostic=None,
        schema_name=None,
        locator="unity_catalog://s/catalog/a",
        kinds=["schema"],
    )
    first = StagedPopulation(id=1, catalog="a", key="a", **base)
    second = StagedPopulation(id=2, catalog="b", key="b", **base)
    assert compatible(first, second, excluded_catalogs=True, withheld=set())
    assert not compatible(first, second, excluded_catalogs=False, withheld=set())
    assert not compatible(first, second, excluded_catalogs=True, withheld={1})
    for field, value in [
        ("epoch", 2),
        ("run_id", 2),
        ("status", "complete"),
        ("status", "failed"),
        ("diagnostic", "changed"),
        ("operation", "tables"),
        ("schema_name", "schema"),
        ("locator", None),
        ("kinds", ["column"]),
    ]:
        changed = StagedPopulation(id=2, catalog="b", key="b", **{**base, field: value})
        assert not compatible(first, changed, excluded_catalogs=True, withheld=set())


@pytest.mark.parametrize("after_commit", [False, True])
def test_cross_catalog_group_recovers_atomic_receipts(world, after_commit, monkeypatch):
    # A lost acknowledgement or pre-commit crash cannot skip a population or duplicate receipts/counters.
    crashed = False

    def capture(session):
        # Retain the committed unit marker before telemetry consumes it.
        batch = session.info.get("unity_application_batch", {})
        if batch.get("populations", 0) > 1:
            session.info["receipt_group_test"] = True

    def interrupt(session):
        # Exercise an actual database boundary, not a mocked scanner success result.
        nonlocal crashed
        if (
            not crashed
            and not session.in_nested_transaction()
            and session.info.get("receipt_group_test")
        ):
            crashed = True
            raise CrashedWorker()

    with provider(world) as remote:
        sparse(world, remote)
        event.listen(Session, "before_commit", capture)
        event.listen(
            Session, "after_commit" if after_commit else "before_commit", interrupt
        )
        try:
            with pytest.raises(CrashedWorker):
                scan(world)
        finally:
            event.remove(Session, "before_commit", capture)
            event.remove(
                Session, "after_commit" if after_commit else "before_commit", interrupt
            )
        assert crashed
        # Recovery must use the original accepted settings, even if the operator rolls the feature back meanwhile.
        monkeypatch.setenv("UNITY_STAGING_ENUMERATION_REPLAY_COUNT", "1")
        monkeypatch.setenv(
            "UNITY_STAGING_ENUMERATION_REPLAY_EXCLUDED_CATALOGS", "false"
        )
        result = recover(world)
        pinned = world[0].get_one(SourceSystemSyncRun, result.id).performance_settings
        assert (
            pinned is not None
            and pinned["enumeration_replay_excluded_catalogs"] is True
        )
        assert result.status == "succeeded", result.error_code
        receipt_set(world, result.id)
        assert result.assets_created == result.assets_discovered == len(assets(world))


def test_apply_rejects_incompatible_offered_prefix(world, monkeypatch):
    # A detached or malformed proposal cannot make the mutating boundary skip unchecked catalog completeness.
    from app.unity_catalog.sync.staging_store import advance_application

    checked = False
    original = sync_service._batch

    def inspect(context, batch, roots, warning, factory, staging_checkpoint=None):
        # The ordinary transaction performs all real application; an isolated savepoint probes invalid advancement only.
        nonlocal checked
        checkpoint = staging_checkpoint
        if (
            checkpoint
            and checkpoint[0].startswith("enumeration:")
            and len(batch.enumerations) > 1
            and not checked
        ):
            checked = True
            with factory() as db:
                state = db.get_one(StagedDiscovery, context.run_id)
                # Extend the offer into a different operation; never modify frozen accepted input to test rejection.
                invalid_end = db.scalars(
                    select(StagedPopulation.id)
                    .where(
                        StagedPopulation.run_id == context.run_id,
                        StagedPopulation.epoch == state.epoch,
                        StagedPopulation.id > checkpoint[1],
                    )
                    .order_by(StagedPopulation.id)
                    .limit(1)
                ).one()
                with pytest.raises(ConnectorDiscoveryError):
                    advance_application(
                        db, context.run_id, (checkpoint[0], invalid_end)
                    )
                db.rollback()
                assert state.enumeration_cursor < checkpoint[1]
        return original(
            context, batch, roots, warning, factory, staging_checkpoint=checkpoint
        )

    monkeypatch.setattr(sync_service, "_batch", inspect)
    with provider(world) as remote:
        sparse(world, remote)
        result = scan(world)
        assert result.status == "succeeded" and checked
        receipt_set(world, result.id)


def test_repeatable_receipt_coalescing_benchmark(world, monkeypatch):
    # Opt-in timing uses one unchanged sparse fixture and rotated candidates; it never runs a public stress campaign.
    output = os.environ.get("UNITY_RECEIPT_BENCHMARK_OUTPUT")
    if not output:
        pytest.skip(
            "Set UNITY_RECEIPT_BENCHMARK_OUTPUT under project test-results for the isolated timing campaign"
        )
    target = Path(output).resolve()
    assert target.is_relative_to(Path(__file__).resolve().parents[3] / "test-results")
    trials = []
    campaign_started = perf_counter()
    with provider(world) as remote:
        sparse(world, remote, excluded=500)
        monkeypatch.setenv("UNITY_STAGING_ENUMERATION_REPLAY_COUNT", "1")
        assert scan(world).status == "succeeded"
        expected = deepcopy(exact(world))
        priming_id = (
            world[0]
            .scalars(
                select(SourceSystemSyncRun.id)
                .where(SourceSystemSyncRun.source_system_id == world[3].id)
                .order_by(SourceSystemSyncRun.id.desc())
                .limit(1)
            )
            .one()
        )
        expected_withheld = withheld_set(world, priming_id)
        assert len(expected_withheld) == 500
        for repetition, order in enumerate(
            [(1, 10, 25, 100), (25, 100, 1, 10), (100, 25, 10, 1)], start=1
        ):
            for count in order:
                assert perf_counter() - campaign_started < 1800, (
                    "Campaign time budget exceeded"
                )
                assert shutil.disk_usage(target.parent).free > 20 * 1024**3, (
                    "Disk reserve reached"
                )
                monkeypatch.setenv("UNITY_STAGING_ENUMERATION_REPLAY_COUNT", str(count))
                before = perf_counter()
                measured = measured_scan(world, remote)
                assert exact(world) == expected
                assert (
                    measured["created"]
                    == measured["changed"]
                    == measured["missing"]
                    == 0
                )
                run = world[0].scalar(
                    select(SourceSystemSyncRun)
                    .where(SourceSystemSyncRun.source_system_id == world[3].id)
                    .order_by(SourceSystemSyncRun.id.desc())
                    .limit(1)
                )
                assert (
                    run is not None
                    and run.completed_at is not None
                    and run.started_at is not None
                )
                populations = receipt_set(world, run.id)
                assert withheld_set(world, run.id) == expected_withheld
                assert world[0].get_one(StagedDiscovery, run.id).phase == "finished"
                trials.append(
                    {
                        "repetition": repetition,
                        "count": count,
                        "run_id": run.id,
                        "pure_execution_seconds": (
                            run.completed_at - run.started_at
                        ).total_seconds(),
                        "queue_seconds": (
                            run.started_at - run.created_at
                        ).total_seconds(),
                        "verification_inclusive_seconds": perf_counter() - before,
                        "exact": True,
                        "populations": populations,
                        "measurement": measured,
                    }
                )
                target.write_text(json.dumps({"trials": trials}, indent=2, default=str))

                # Use the ordinary automatic reporting path; captured telemetry remains independent of correctness receipts.
                from app.source_systems.benchmark_reporting import analyze_run

                trial_dir = target.parent / f"trial-{repetition}-{count}"
                trial_dir.mkdir(exist_ok=True)
                validity = trial_dir / "validity.json"
                validity.write_text(
                    json.dumps(
                        {"passed": True, "populations": populations, "exact": True}
                    )
                )
                (trial_dir / "worker-telemetry.json").write_text(
                    json.dumps(
                        {"run_roles": {"scanner": measured["telemetry"]}}, default=str
                    )
                )
                analyze_run(
                    world[0],
                    run.id,
                    target.parent / "automatic-reports",
                    dataset="isolated-500-excluded-two-selected-catalogs",
                    scenario="unchanged",
                    validity=validity,
                    raw_evidence=str(trial_dir),
                )
                if len(trials) == 1:
                    # Actual read-only plans exercise current-run keyset and bounded checkpoint ranges under ordinary SQL budgets.
                    plans = {}
                    for label, sql in {
                        "offer": "SELECT id,catalog,operation,status,diagnostic FROM source_staged_population WHERE run_id=:run AND epoch=1 AND id>:cursor ORDER BY id LIMIT 100",
                        "checkpoint": "SELECT id,catalog,operation,status,diagnostic FROM source_staged_population WHERE run_id=:run AND epoch=1 AND id>:cursor AND id<=:ending ORDER BY id LIMIT 101",
                    }.items():
                        first_id = (
                            world[0]
                            .scalars(
                                select(StagedPopulation.id)
                                .where(StagedPopulation.run_id == run.id)
                                .order_by(StagedPopulation.id)
                                .limit(1)
                            )
                            .one()
                        )
                        plans[label] = world[0].scalar(
                            text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql),
                            {
                                "run": run.id,
                                "cursor": first_id,
                                "ending": first_id + 100,
                            },
                        )
                    target.with_suffix(".plans.json").write_text(
                        json.dumps(plans, indent=2, default=str)
                    )
        assert len({trial["measurement"]["request_count"] for trial in trials}) == 1


@pytest.mark.parametrize("limit", ["count", "bytes", "time"])
def test_cross_catalog_prefix_limits(world, monkeypatch, caplog, limit):
    # Independent budgets can shorten negative-evidence groups without losing any population's exact receipt.
    caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
    monkeypatch.setenv(
        "UNITY_STAGING_ENUMERATION_REPLAY_COUNT", "3" if limit == "count" else "100"
    )
    if limit == "bytes":
        monkeypatch.setenv("UNITY_STAGING_ENUMERATION_REPLAY_BYTES", "1024")
    if limit == "time":
        from app.unity_catalog.sync import staging_store

        tick = 0.0

        def elapsed():
            # Deterministic local construction expiry leaves PostgreSQL transaction and lease clocks real.
            nonlocal tick
            tick += 0.3
            return tick

        monkeypatch.setattr(staging_store, "perf_counter", elapsed)
    with provider(world) as remote:
        sparse(world, remote)
        result = scan(world)
        assert result.status == "succeeded", result.error_code
        receipt_set(world, result.id)
        metrics = batch_metrics(caplog, result.id)["enumeration"]
        assert metrics["max_populations"] <= (
            3 if limit == "count" else 4 if limit == "bytes" else 1
        )
        if limit == "bytes":
            assert metrics["max_payload_bytes"] <= 1024


@pytest.mark.parametrize("action", ["cancel", "revoke"])
def test_live_boundary_vetoes_offered_cross_catalog_group(world, monkeypatch, action):
    # An offered group carries no permission: the ordinary live Source fence can still veto its transaction.
    from app.source_systems.model import SourceSystem
    from app.source_systems.progress import cancel_scan

    original = sync_service._batch
    vetoed = False
    offered = None

    def apply_group(context, batch, roots, warning, factory, staging_checkpoint=None):
        # Change only fixture-owned authority after a group is offered and before the real commit fence.
        nonlocal vetoed, offered
        if len(batch.enumerations) > 1 and not vetoed:
            vetoed = True
            offered = staging_checkpoint
            with factory() as db:
                if action == "cancel":
                    cancel_scan(
                        context.source_id,
                        context.run_id,
                        db,
                        db.get_one(type(world[2]), world[2].id),
                    )
                else:
                    db.get_one(SourceSystem, context.source_id).is_active = False
                    db.commit()
        return original(
            context,
            batch,
            roots,
            warning,
            factory,
            staging_checkpoint=staging_checkpoint,
        )

    monkeypatch.setattr(sync_service, "_batch", apply_group)
    with provider(world) as remote:
        sparse(world, remote)
        result = scan(world)
        assert vetoed and offered is not None
        assert result.status in {"cancelled", "failed"}
        db = world[0]
        state = db.get_one(StagedDiscovery, result.id)
        assert state.enumeration_cursor < offered[1]
        assert (
            db.scalar(
                select(func.count())
                .select_from(StagedFinalizationReceipt)
                .where(
                    StagedFinalizationReceipt.run_id == result.id,
                    StagedFinalizationReceipt.stage == "application_enumeration",
                    StagedFinalizationReceipt.key == f"population:{offered[1]}",
                )
            )
            == 0
        )
        assert all(a.status != "missing" for a in assets(world))


def test_unpinned_history_keeps_original_receipt_contract(world):
    # Enabling the operator feature never changes an old job lacking the new immutable setting.
    from unittest.mock import MagicMock

    from app.core.config import UnityStagingSettings
    from app.unity_catalog.sync.staging_store import StagingStore

    store = StagingStore(
        MagicMock(performance_settings={}),
        world[1],
        UnityStagingSettings(
            enumeration_replay_count=100, enumeration_replay_excluded_catalogs=True
        ),
    )
    assert store.settings.compact_progress is False
    assert store.settings.enumeration_replay_count == 1
    assert store.settings.enumeration_replay_excluded_catalogs is False


def test_excluded_catalog_receipts_preserve_previously_imported_assets(
    world, monkeypatch
):
    # Exclusion is never deletion evidence for prior imports, even when many catalog receipts commit together.
    from app.unity_catalog.connector.mapping import qualified_name

    with provider(world) as remote:
        assert scan(world).status == "succeeded"
        original_ids = {a.id for a in assets(world)}
        sparse(world, remote)
        apply(
            world,
            draft(
                world,
                PolicyInput(
                    default_scan_action="exclude",
                    scope_rules=[
                        ScopeRuleInput(
                            name="Only secondary",
                            logical_key="12345678-1234-1234-1234-123456789013",
                            kind="catalog",
                            match="exact",
                            pattern="secondary",
                            action="include",
                        )
                    ],
                    domain_rules=[
                        DomainRuleInput(
                            name="Only secondary",
                            logical_key="12345678-1234-1234-1234-123456789013",
                            kind="catalog",
                            match="exact",
                            pattern="secondary",
                            action="domain",
                            domain_id=world[4][0].id,
                        )
                    ],
                ),
            ),
        )
        monkeypatch.setenv("UNITY_STAGING_ENUMERATION_REPLAY_COUNT", "1")
        assert scan(world).status == "succeeded"
        expected = exact(world)
        monkeypatch.setenv("UNITY_STAGING_ENUMERATION_REPLAY_COUNT", "100")
        grouped = scan(world)
        assert grouped.status == "succeeded"
        assert exact(world) == expected
        assert {a.id for a in assets(world)} == original_ids
        assert grouped.assets_marked_missing == 0
        main = qualified_name(world[3].code, "main")
        retained = [
            a
            for a in assets(world)
            if a.external_qualified_name == main
            or (a.external_qualified_name or "").startswith(main + "/")
        ]
        assert retained and all(
            a.status == "active" and not a.scan_eligible for a in retained
        )
        assert grouped.started_at is not None
        # A catalog can be observed structurally while its excluded descendants remain unvisited.
        for asset in retained:
            if asset.external_qualified_name != main:
                assert (
                    asset.last_seen_at is not None
                    and asset.last_seen_at < grouped.started_at
                )


def test_persisted_job_without_snapshots_gets_conservative_receipt_limits(world):
    # Claim-time pinning of an old unconfigured job must not opt it into the new operator's grouping contract.
    from app.source_systems.scan_performance import pin_configuration

    with provider(world):
        db = world[0]
        old = SourceSystemSyncRun(
            source_system_id=world[3].id,
            scan_policy_id=world[3].active_scan_policy_id,
            trigger_type="manual",
        )
        db.add(old)
        db.flush()
        assert old.id is not None and old.performance_settings is None
        pin_configuration(db, old)
        pinned = old.performance_settings
        assert pinned is not None
        assert pinned["enumeration_replay_count"] == 1
        assert pinned["enumeration_replay_excluded_catalogs"] is False
        assert pinned["enumeration_replay_bytes"] == 65536
        assert pinned["enumeration_replay_seconds"] == 0.25
        db.rollback()
