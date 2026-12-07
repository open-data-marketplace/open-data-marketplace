"""Exercise provider Quality writes against PostgreSQL without the Soda adapter."""

import hashlib
import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from alembic.config import Config
from fastapi import HTTPException
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.core.database.session import SessionLocal, engine
from app.data_issues.model import DataIssue, DataIssueSubject
from app.data_quality import provider_writes as writes
from app.data_quality import service
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.schemas import DataQualityResultInput
from app.domains.feature_scope import DomainFeatureScope
from app.domains.model import Domain
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database",
)


@dataclass(frozen=True)
class Catalogue:
    """One independent collector, governed Asset and batch transaction for a test."""

    db: Session
    actor: User
    asset_id: int
    domain_id: int
    run_id: int
    identity: writes.ProviderIdentity
    definition: writes.ProviderCheckDefinition


@pytest.fixture
def catalogue(mysql_catalogue: tuple[Engine, Config]) -> Iterator[Catalogue]:
    # The repository fixture owns a disposable schema, including immutable evidence.
    with SessionLocal() as db:
        token = uuid4().hex
        actor = User(username=token, email="", password="unused", role="admin")
        db.add(actor)
        db.flush()
        domain = Domain(
            name=token,
            description="Provider contract tests",
            functional_owner_id=actor.id,
        )
        db.add(domain)
        db.flush()
        source = SourceSystem(
            code=token, name=token, source_type="mysql", data_domain_id=domain.id
        )
        db.add(source)
        db.flush()
        kind = db.scalar(select(AssetType.id).where(AssetType.code == "table"))
        assert kind is not None
        asset = Asset(name=token, asset_type_id=kind, source_system_id=source.id)
        run = SourceSystemSyncRun(
            source_system_id=source.id, trigger_type="manual", job_kind="quality"
        )
        db.add_all([asset, run])
        db.flush()
        definition = writes.ProviderCheckDefinition(
            asset_id=asset.id,
            external_check_id="check-A",
            name="Required identifiers",
            description="All customers have an identifier",
            definition="missing_count(id) = 0",
            check_type="missing_count",
            external_url=None,
            scope_json={
                "datasource_id": "first",
                "catalog_asset_id": asset.id,
                "dataset_id": "customers",
            },
            provider_updated_at=datetime.now(UTC),
            observed_at=datetime.now(UTC).replace(tzinfo=None),
            evaluation_status="pass",
        )
        db.commit()
        yield Catalogue(
            db,
            actor,
            asset.id,
            domain.id,
            run.id,
            writes.ProviderIdentity("soda", f"source-system:{source.id}"),
            definition,
        )


def observation(
    world: Catalogue,
    identity: str,
    *,
    age: int = 0,
    outcome: str = "pass",
    datasource: str = "first",
) -> DataQualityResultInput:
    # Keep provider evidence identities distinct from server-assigned Check identities.
    observed_at = world.definition.observed_at
    assert observed_at is not None
    return DataQualityResultInput.model_validate(
        {
            "check_id": 1,
            "external_result_id": identity,
            "outcome": outcome,
            "executed_at": observed_at + timedelta(seconds=age),
            "measured_value": 0 if outcome == "pass" else 3,
            "definition_snapshot": world.definition.definition,
            "scope_snapshot_json": {"dataset_id": "customers"},
            "mapping_snapshot_json": {
                "datasource_id": datasource,
                "catalog_asset_id": world.asset_id,
            },
        }
    )


def ingest(world: Catalogue, check_id: int, result: DataQualityResultInput) -> bool:
    # Use the same public write contract available to any authorized collector.
    return writes.ingest_provider_observation(
        world.db,
        world.identity,
        check_id=check_id,
        external_check_id=world.definition.external_check_id,
        result=result,
        ingestion_run_id=world.run_id,
    )


def test_upsert_preserves_governance_and_never_commits_the_callers_batch(
    catalogue: Catalogue,
) -> None:
    # Provider metadata may evolve without replacing the Check or its steward settings.
    db = catalogue.db
    first = writes.upsert_provider_check(db, catalogue.identity, catalogue.definition)
    assert first.created
    with SessionLocal() as observer:
        assert observer.get(DataQualityCheck, first.check_id) is None
    check = db.get_one(DataQualityCheck, first.check_id)
    check.status, check.severity, check.weight = "inactive", "critical", Decimal("7")
    db.flush()
    second = writes.upsert_provider_check(
        db,
        catalogue.identity,
        replace(catalogue.definition, name="Updated provider label"),
    )
    assert not second.created and second.check_id == first.check_id
    assert (check.status, check.severity, check.weight) == (
        "inactive",
        "critical",
        Decimal("7"),
    )
    assert check.name == "Updated provider label"
    assert (
        check.provider_updated_at is not None
        and check.provider_updated_at.tzinfo is None
    )
    db.rollback()
    with SessionLocal() as observer:
        assert observer.get(DataQualityCheck, first.check_id) is None


def test_observations_keep_retry_hash_and_history_order_without_committing(
    catalogue: Catalogue,
) -> None:
    # A replay must not overwrite evidence; older measurements stay historical.
    db = catalogue.db
    check = writes.upsert_provider_check(db, catalogue.identity, catalogue.definition)
    assert ingest(catalogue, check.check_id, observation(catalogue, "latest", age=10))
    assert ingest(catalogue, check.check_id, observation(catalogue, "older", age=-10))
    assert not ingest(
        catalogue,
        check.check_id,
        observation(catalogue, "latest", age=20, outcome="fail"),
    )
    writes.refresh_provider_assessments(db, [catalogue.asset_id])
    with SessionLocal() as observer:
        assert observer.get(DataQualityCheck, check.check_id) is None
    results = list(
        db.scalars(
            select(DataQualityResult).where(
                DataQualityResult.check_id == check.check_id
            )
        )
    )
    assert {row.external_result_id: row.record_status for row in results} == {
        "latest": "current",
        "older": "archived",
    }
    digest = hashlib.sha256(
        json.dumps(
            [catalogue.identity.external_instance, check.check_id, "check-A", "latest"]
        ).encode()
    ).hexdigest()
    execution = db.get_one(
        DataQualityExecution,
        next(row.execution_id for row in results if row.external_result_id == "latest"),
    )
    assert execution.external_execution_id == f"observation:{digest}"
    assert all(row.ingestion_run_id == catalogue.run_id for row in results)
    db.commit()
    with SessionLocal() as observer:
        assert observer.get(DataQualityCheck, check.check_id) is not None


def test_paused_domain_blocks_provider_upsert_and_observation(
    catalogue: Catalogue,
) -> None:
    # A trusted scan cannot override current Domain contribution availability.
    db = catalogue.db
    check = writes.upsert_provider_check(db, catalogue.identity, catalogue.definition)
    db.commit()
    db.add(
        DomainFeatureScope(
            domain_id=catalogue.domain_id, quality_remediation_enabled=False
        )
    )
    db.commit()
    with pytest.raises(HTTPException) as denied:
        writes.upsert_provider_check(db, catalogue.identity, catalogue.definition)
    assert denied.value.status_code == 403
    db.rollback()
    with pytest.raises(HTTPException) as denied:
        ingest(catalogue, check.check_id, observation(catalogue, "blocked"))
    assert denied.value.status_code == 403
    db.rollback()
    assert (
        db.scalar(
            select(func.count())
            .select_from(DataQualityResult)
            .where(DataQualityResult.check_id == check.check_id)
        )
        == 0
    )


def test_issue_failure_rolls_back_check_result_and_issue_for_retry(
    catalogue: Catalogue, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Failure after Issue creation must leave no partial provider evidence on rollback.
    db = catalogue.db
    original = service.process_quality_result

    def fail_after_issue(*args, **kwargs):
        # Exercise the actual Issue write before simulating a failed downstream effect.
        assert original(*args, **kwargs) is not None
        raise RuntimeError("Issue intake interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(service, "process_quality_result", fail_after_issue)
        first = writes.upsert_provider_check(
            db, catalogue.identity, catalogue.definition
        )
        with pytest.raises(RuntimeError, match="Issue intake interrupted"):
            ingest(
                catalogue,
                first.check_id,
                observation(catalogue, "failure", outcome="fail"),
            )
        db.rollback()
    assert db.get(DataQualityCheck, first.check_id) is None
    assert (
        db.scalar(
            select(DataIssue.id)
            .join(DataIssueSubject)
            .where(DataIssueSubject.asset_id == catalogue.asset_id)
        )
        is None
    )
    retry = writes.upsert_provider_check(db, catalogue.identity, catalogue.definition)
    assert ingest(
        catalogue, retry.check_id, observation(catalogue, "failure", outcome="fail")
    )
    db.commit()
    assert (
        db.scalar(
            select(DataIssue.id)
            .join(DataIssueSubject)
            .where(DataIssueSubject.asset_id == catalogue.asset_id)
        )
        is not None
    )


def test_retirement_requires_admin_matching_provider_and_caller_commit(
    catalogue: Catalogue,
) -> None:
    # An authorized retirement preserves results and is reversible until its coordinator commits.
    db = catalogue.db
    check = writes.upsert_provider_check(db, catalogue.identity, catalogue.definition)
    assert ingest(catalogue, check.check_id, observation(catalogue, "retained"))
    db.commit()
    guest = User(id=catalogue.actor.id, username="guest", role="guest")
    with pytest.raises(HTTPException) as denied:
        writes.retire_provider_checks(db, guest, catalogue.identity, [check.check_id])
    assert denied.value.status_code == 403
    with pytest.raises(HTTPException) as conflict:
        writes.retire_provider_checks(
            db,
            catalogue.actor,
            writes.ProviderIdentity("other", "other"),
            [check.check_id],
        )
    assert conflict.value.status_code == 409
    writes.retire_provider_checks(
        db, catalogue.actor, catalogue.identity, [check.check_id]
    )
    db.rollback()
    assert db.get_one(DataQualityCheck, check.check_id).status == "active"
    writes.retire_provider_checks(
        db, catalogue.actor, catalogue.identity, [check.check_id]
    )
    db.commit()
    assert db.get_one(DataQualityCheck, check.check_id).status == "deprecated"
    assert (
        db.scalar(
            select(DataQualityResult.id).where(
                DataQualityResult.check_id == check.check_id
            )
        )
        is not None
    )


def test_mapping_removal_is_scoped_authorized_and_transaction_participating(
    catalogue: Catalogue,
) -> None:
    # Shared scopes and other collectors survive removal of one retained mapping.
    db = catalogue.db
    first = writes.upsert_provider_check(db, catalogue.identity, catalogue.definition)
    assert ingest(
        catalogue,
        first.check_id,
        observation(catalogue, "kept", age=-10, datasource="other"),
    )
    assert ingest(catalogue, first.check_id, observation(catalogue, "removed"))
    other = writes.upsert_provider_check(
        db,
        writes.ProviderIdentity("another-provider", "another-instance"),
        catalogue.definition,
    )
    db.commit()
    mapping = writes.ProviderMappingScope(
        catalogue.identity, "first", catalogue.asset_id
    )
    # Administrative mapping cleanup remains available when new contributions pause.
    db.add(
        DomainFeatureScope(
            domain_id=catalogue.domain_id, quality_remediation_enabled=False
        )
    )
    db.commit()
    guest = User(id=catalogue.actor.id, username="guest", role="guest")
    with pytest.raises(HTTPException) as denied:
        writes.remove_provider_mapping_evidence(db, guest, mapping)
    assert denied.value.status_code == 403
    writes.remove_provider_mapping_evidence(db, catalogue.actor, mapping)
    db.rollback()
    assert (
        db.scalar(
            select(func.count())
            .select_from(DataQualityResult)
            .where(DataQualityResult.check_id == first.check_id)
        )
        == 2
    )
    writes.remove_provider_mapping_evidence(db, catalogue.actor, mapping)
    db.commit()
    remaining = db.scalars(
        select(DataQualityResult).where(DataQualityResult.check_id == first.check_id)
    ).one()
    assert (
        remaining.external_result_id == "kept" and remaining.record_status == "current"
    )
    scope = db.get_one(DataQualityCheck, first.check_id).scope_json
    assert scope is not None and scope["datasource_id"] == "other"
    assert db.get(DataQualityCheck, other.check_id) is not None


def test_concurrent_provider_retries_keep_one_check_and_observation(
    catalogue: Catalogue,
) -> None:
    # Independent collector transactions must converge on the same retained evidence.
    ready = Barrier(2)

    def collect() -> tuple[int, bool, bool]:
        # Each worker owns a fresh Session and commits its complete normalized batch.
        with SessionLocal() as db:
            ready.wait(timeout=10)
            receipt = writes.upsert_provider_check(
                db, catalogue.identity, catalogue.definition
            )
            retained = writes.ingest_provider_observation(
                db,
                catalogue.identity,
                check_id=receipt.check_id,
                external_check_id=catalogue.definition.external_check_id,
                result=observation(catalogue, "same-observation"),
                ingestion_run_id=catalogue.run_id,
            )
            writes.refresh_provider_assessments(db, [catalogue.asset_id])
            db.commit()
            return receipt.check_id, receipt.created, retained

    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(collect), workers.submit(collect)]
        receipts = [future.result(timeout=30) for future in futures]
    assert receipts[0][0] == receipts[1][0]
    assert sorted(receipt[1] for receipt in receipts) == [False, True]
    assert sorted(receipt[2] for receipt in receipts) == [False, True]
    assert (
        catalogue.db.scalar(
            select(func.count())
            .select_from(DataQualityResult)
            .where(DataQualityResult.check_id == receipts[0][0])
        )
        == 1
    )
