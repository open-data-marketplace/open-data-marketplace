"""Permanent source removal preserves business identities and is atomic on MySQL."""

from collections.abc import Generator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.audit.model import AuditRecord
from app.business_rules.model import BusinessRule, BusinessRuleDataQualityCheck
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.models.term import BusinessTerm
from app.classifications.model import Classification, ClassificationAssignment
from app.core.database.session import engine
from app.data_issues.model import (
    DataIssue,
    DataIssueEvidence,
    DataIssueQualityCondition,
    DataIssueQualityOccurrence,
    DataIssueSubject,
)
from app.data_products.compatibility_service import read_compatibility
from app.data_products.model import DataProduct, DataProductAsset, DataProductFamily
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.domains.model import Domain
from app.glossaries.ai_mapping.model import MappingAnalysis, MappingSuggestion
from app.glossaries.model import Glossary
from app.logical_data_models.ai_mapping.model import (
    PhysicalMappingAnalysis,
    PhysicalMappingSuggestion,
)
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.source_systems import deletion_service
from app.source_systems.execution_lock import source_execution_lock
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.tags.models import Tag, TagAssignment
from app.unity_catalog.sql_warehouse.model import DatabricksAuditEvent
from app.users.model import User
from tests.publication_fixture import publish_fixture

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


@pytest.fixture
def world(
    mysql_catalogue,
) -> Generator[
    tuple[Session, User, SourceSystem, SourceSystem, list[Asset]], None, None
]:
    # Each scenario uses distinct records in a private migrated catalogue, never application data.
    isolated, _ = mysql_catalogue
    with Session(isolated, expire_on_commit=False) as db:
        token = uuid4().hex
        actor = User(
            username=token,
            email=f"{token}@example.test",
            password="unused",
            role="admin",
        )
        source = SourceSystem(
            code=token, name=f"Delete source {token}", source_type="mysql"
        )
        other = SourceSystem(
            code=f"other_{token}", name=f"Keep source {token}", source_type="mysql"
        )
        db.add_all([actor, source, other])
        db.flush()
        kinds = {kind.code: kind.id for kind in db.scalars(select(AssetType))}
        assets = [
            Asset(
                name="Delete table",
                asset_type_id=kinds["table"],
                source_system_id=source.id,
            ),
            Asset(
                name="Delete column",
                asset_type_id=kinds["column"],
                source_system_id=source.id,
                status="archived",
            ),
            Asset(
                name="Keep table",
                asset_type_id=kinds["table"],
                source_system_id=other.id,
            ),
        ]
        db.add_all(assets)
        db.commit()
        # Excluded catalogue rows still belong to the deletion, regardless of normal read visibility.
        db.execute(
            update(Asset).where(Asset.id == assets[1].id).values(scan_eligible=False)
        )
        db.commit()
        yield db, actor, source, other, assets
        db.rollback()


@pytest.mark.parametrize("retain_assets", [False, True])
def test_source_deletion_assesses_only_promised_outputs(
    migration_catalogue, retain_assets
) -> None:
    # Published releases cannot be cleaned up inside the shared deletion fixture.
    isolated, _ = migration_catalogue
    with Session(isolated, expire_on_commit=False) as db:
        _assert_published_output_deletion(db, retain_assets)


def _assert_published_output_deletion(db: Session, retain_assets: bool) -> None:
    key = uuid4().hex
    actor = User(
        username=key, email=f"{key}@example.test", password="unused", role="admin"
    )
    db.add(actor)
    db.flush()
    domain = Domain(
        name=f"Compatibility {uuid4().hex}",
        description="Published output ownership",
        functional_owner_id=actor.id,
    )
    db.add(domain)
    db.flush()
    promised, unrelated, unpublished = [
        DataProduct(
            name=f"{label} {uuid4().hex}",
            definition="A published output",
            type="source-system aligned",
            update_frequency="daily",
            data_product_owner_id=actor.id,
            domain_id=domain.id,
            certification_status=False,
        )
        for label in ("Promised", "Unrelated", "Unpublished")
    ]
    db.add_all([promised, unrelated, unpublished])
    db.flush()
    release = publish_fixture(db, promised, actor=actor)
    publish_fixture(db, unrelated, actor=actor)
    output = db.scalars(
        select(Asset)
        .join(DataProductAsset)
        .where(DataProductAsset.data_product_id == promised.id)
    ).one()
    assert output.source_system_id is not None
    # An unpublished Product's live membership is not a published promise.
    extra = Asset(
        name="Not in the release",
        asset_type_id=output.asset_type_id,
        source_system_id=output.source_system_id,
        product_family_id=unpublished.family_id,
    )
    db.add(extra)
    db.flush()
    db.add(DataProductAsset(data_product_id=unpublished.id, asset_id=extra.id))
    db.commit()
    published_at = promised.last_updated
    source_id = output.source_system_id
    output_id = output.id

    deletion_service.delete_source_system(
        source_id, db, actor, retain_assets=retain_assets
    )
    db.expire_all()

    assert promised.status == unrelated.status == "published"
    assert promised.current_published_version == release.version
    assert promised.last_updated == published_at
    assert (
        unrelated.compatibility_status
        == unpublished.compatibility_status
        == "not_assessed"
    )
    evidence = read_compatibility(promised.id, db, actor)
    if retain_assets:
        assert evidence.status == "not_assessed"
        assert evidence.sources == []
        retained = db.get(Asset, output_id)
        assert retained is not None and retained.source_system_id is None
    else:
        assert evidence.status == "broken"
        assert evidence.version == release.version
        assert evidence.checked_at is not None
        (assessment,) = evidence.sources
        assert assessment.source_system_id == source_id
        assert assessment.scan_run_id is None
        assert all(
            finding.code == "SOURCE_SYSTEM_OUTPUT_REMOVED"
            and finding.category == "breaking"
            for finding in assessment.findings
        )
        assert any(
            isinstance(finding.before, dict) and finding.before["asset_id"] == output_id
            for finding in assessment.findings
        )


@pytest.mark.parametrize("retain_assets", [False, True])
def test_removes_mappings_and_lineage_but_keeps_business_records(
    world, retain_assets
) -> None:
    # Every shared business identity survives removal of its physical implementation.
    db, actor, source, other, assets = world
    source_id = source.id
    table, column, kept = assets
    token = uuid4().hex
    domain = Domain(
        name=token, description="Business context", functional_owner_id=actor.id
    )
    family = DataProductFamily()
    db.add_all([domain, family])
    db.flush()
    glossary = Glossary(
        name=token,
        description="Definitions",
        domain_id=domain.id,
        glossary_owner_id=actor.id,
    )
    product = DataProduct(
        name=token,
        definition="Keep product",
        type="source-system aligned",
        update_frequency="daily",
        data_product_owner_id=actor.id,
        certification_status=False,
        domain_id=domain.id,
        family_id=family.id,
    )
    model = LogicalDataModel(name=token, code=token, data_domain_id=domain.id)
    tag = Tag(name=token, slug=token)
    issue = DataIssue(
        title="Keep issue",
        severity="high",
        priority="medium",
        description="Concern survives source removal",
        data_domain_id=domain.id,
        origin="MANUAL",
    )
    db.add_all([glossary, product, model, tag, issue])
    db.flush()
    term = BusinessTerm(
        name=token,
        definition="Keep meaning",
        glossary_id=glossary.id,
        business_term_owner_id=actor.id,
    )
    entity = LogicalEntity(name=token, code=token, logical_data_model_id=model.id)
    db.add_all([term, entity])
    db.flush()
    attribute = LogicalAttribute(name=token, code=token, logical_entity_id=entity.id)
    db.add(attribute)
    db.flush()
    # Product membership requires an explicit family claim on each included Asset.
    table.product_family_id = family.id
    kept.product_family_id = family.id
    db.flush()
    classification = db.scalars(select(Classification).limit(1)).one()
    links = [
        DataProductAsset(
            data_product_id=product.id, asset_id=table.id, family_id=family.id
        ),
        DataProductAsset(
            data_product_id=product.id, asset_id=kept.id, family_id=family.id
        ),
        BusinessTermAssetMapping(business_term_id=term.id, asset_id=column.id),
        LogicalEntityAssetMapping(logical_entity_id=entity.id, asset_id=table.id),
        LogicalAttributeAssetMapping(
            logical_attribute_id=attribute.id, asset_id=column.id
        ),
        TagAssignment(
            tag_id=tag.id,
            entity_type="data_asset",
            entity_id=column.id,
            assigned_by=actor.id,
        ),
        ClassificationAssignment(
            classification_id=classification.id,
            target_type="DATA_ASSET",
            target_id=column.id,
            created_by=actor.id,
        ),
        DataIssueSubject(issue_id=issue.id, role="PRIMARY", asset_id=column.id),
        DataIssueSubject(
            issue_id=issue.id, role="AFFECTED", source_system_id=source_id
        ),
    ]
    db.add_all(links)
    now = datetime.now(UTC).replace(tzinfo=None)
    run = SourceSystemSyncRun(
        source_system_id=other.id, status="succeeded", trigger_type="manual"
    )
    db.add(run)
    db.flush()
    relation_type = db.scalars(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "data_flow")
    ).one()
    # Another platform recorded this edge: deleting either endpoint must still remove its evidence.
    relation = AssetRelationship(
        relationship_type_id=relation_type.id,
        source_asset_id=kept.id,
        target_asset_id=table.id,
    )
    db.add(relation)
    db.flush()
    observation = SourceLineageObservation(
        source_system_id=other.id,
        provider="test",
        observation_key=token,
        relationship_id=relation.id,
        upstream_asset_id=kept.id,
        downstream_asset_id=table.id,
        first_seen_at=now,
        last_seen_at=now,
        first_run_id=run.id,
        last_run_id=run.id,
    )
    check = DataQualityCheck(asset_id=column.id, name="Removed physical check")
    execution = DataQualityExecution(execution_status="completed", started_at=now)
    db.add_all([observation, check, execution])
    db.flush()
    result = DataQualityResult(
        check_id=check.id,
        execution_id=execution.id,
        outcome="fail",
        record_status="current",
        executed_at=now,
    )
    condition = DataIssueQualityCondition(
        check_id=check.id,
        asset_id=column.id,
        fingerprint=token,
        scope_json="{}",
        active_issue_id=issue.id,
    )
    db.add_all([result, condition])
    db.flush()
    evidence = DataIssueEvidence(
        issue_id=issue.id,
        evidence_type="quality_result",
        explanation="Keep investigation notes",
        result_id=result.id,
    )
    occurrence = DataIssueQualityOccurrence(
        issue_id=issue.id,
        condition_id=condition.id,
        result_id=result.id,
        detected_at=now,
    )
    db.add_all([evidence, occurrence])
    # Physical quality evidence and AI proposals must not pin deleted Assets or remove their Terms/Rules.
    business_rule = BusinessRule(
        rule_key=token,
        version=1,
        name="Keep rule",
        data_domain_id=domain.id,
        owner_id=actor.id,
        steward_id=actor.id,
        created_by_id=actor.id,
        code=token,
        rule_type="VALIDATION",
    )
    analysis = MappingAnalysis(
        requester_id=actor.id,
        glossary_id=glossary.id,
        asset_id=table.id,
        scope_context={},
        prompt_version="test",
        model_identifier="test",
        provider="test",
    )
    assessment = DataQualityAssessment(
        asset_id=column.id,
        coverage=0,
        rag_status="unknown",
        record_status="current",
        policy_version="test",
        assessed_at=now,
    )
    db.add_all([business_rule, analysis, assessment])
    db.flush()
    db.add_all(
        [
            BusinessRuleDataQualityCheck(
                business_rule_id=business_rule.id, data_quality_check_id=check.id
            ),
            MappingSuggestion(
                analysis_id=analysis.id,
                glossary_id=glossary.id,
                business_term_id=term.id,
                asset_id=column.id,
                reason="Physical candidate",
                term_context={},
                asset_context={},
            ),
        ]
    )
    db.commit()

    # Minimized provider audit belongs to this Source and must not block removal of its run history.
    provider_run = SourceSystemSyncRun(
        source_system_id=source_id, status="succeeded", trigger_type="manual"
    )
    db.add(provider_run)
    db.flush()
    db.add(
        DatabricksAuditEvent(
            source_system_id=source_id,
            fingerprint="a" * 64,
            event_time=now,
            run_id=provider_run.id,
            context={},
        )
    )
    db.commit()
    deletion_service.delete_source_system(
        source_id, db, actor, retain_assets=retain_assets
    )
    db.expire_all()
    assert db.get(SourceSystem, source_id) is None
    assert db.get(DatabricksAuditEvent, (source_id, "a" * 64)) is None
    assert db.get(SourceSystem, other.id) is not None
    assert db.get(Asset, kept.id) is not None
    for model_type, record in [
        (DataProduct, product),
        (LogicalDataModel, model),
        (LogicalEntity, entity),
        (LogicalAttribute, attribute),
        (BusinessTerm, term),
        (Tag, tag),
        (Classification, classification),
        (DataIssue, issue),
        (BusinessRule, business_rule),
    ]:
        assert db.get(model_type, record.id) is not None
    if retain_assets:
        # Every Asset link and quality result survives; only the removed Source's Issue link disappears.
        for record in [
            *links[:8],
            relation,
            observation,
            check,
            result,
            condition,
            occurrence,
            analysis,
            assessment,
        ]:
            assert db.get(type(record), record.id) is not None
        assert db.get(DataIssueEvidence, evidence.id).result_id == result.id
        assert db.get(Asset, table.id).source_system_id is None
        assert db.get(Asset, column.id).source_system_id is None
        assert db.get(Asset, column.id).status == "archived"
        return
    for model_type in (
        BusinessTermAssetMapping,
        LogicalEntityAssetMapping,
        LogicalAttributeAssetMapping,
        TagAssignment,
        ClassificationAssignment,
        DataIssueSubject,
        SourceLineageObservation,
        AssetRelationship,
        DataIssueQualityCondition,
        DataIssueQualityOccurrence,
        DataQualityResult,
        DataQualityCheck,
        DataQualityAssessment,
        MappingAnalysis,
        MappingSuggestion,
        BusinessRuleDataQualityCheck,
    ):
        assert db.scalar(select(func.count()).select_from(model_type)) == 0
    assert db.scalar(select(func.count()).select_from(DataProductAsset)) == 1
    assert db.get(DataIssueEvidence, evidence.id).result_id is None
    assert (
        db.scalar(
            select(AuditRecord.id).where(AuditRecord.operation == "delete").limit(1)
        )
        is not None
    )


def test_removes_physical_proposals_without_removing_other_source_work(world) -> None:
    # Both selected scopes and cross-source proposals release deleted Assets; logical meaning survives.
    db, actor, source, other, assets = world
    table, column, kept = assets
    token = uuid4().hex
    model = LogicalDataModel(name=token, code=token)
    db.add(model)
    db.flush()
    entity = LogicalEntity(name=token, code=token, logical_data_model_id=model.id)
    db.add(entity)
    analyses = [
        PhysicalMappingAnalysis(
            requester_id=actor.id,
            logical_model_id=model.id,
            asset_id=asset.id,
            scope_context={},
            prompt_version="test",
            model_identifier="test",
            provider="test",
        )
        for asset in (table, kept)
    ]
    db.add_all(analyses)
    db.flush()
    # A removed scope owns all its proposals; a retained scope loses only proposals for removed Assets.
    proposals = [
        PhysicalMappingSuggestion(
            analysis_id=analysis.id,
            logical_entity_id=entity.id,
            asset_id=asset.id,
            reason="Physical candidate",
            logical_context={},
            asset_context={},
        )
        for analysis, asset in (
            (analyses[0], kept),
            (analyses[1], column),
            (analyses[1], kept),
        )
    ]
    db.add_all(proposals)
    db.commit()
    analysis_ids = [analysis.id for analysis in analyses]
    proposal_ids = [proposal.id for proposal in proposals]

    deletion_service.delete_source_system(source.id, db, actor)
    db.expire_all()
    assert db.get(PhysicalMappingAnalysis, analysis_ids[0]) is None
    assert db.get(PhysicalMappingAnalysis, analysis_ids[1]) is not None
    assert db.get(PhysicalMappingSuggestion, proposal_ids[0]) is None
    assert db.get(PhysicalMappingSuggestion, proposal_ids[1]) is None
    assert db.get(PhysicalMappingSuggestion, proposal_ids[2]) is not None
    assert db.get(SourceSystem, other.id) is not None
    assert db.get(Asset, kept.id) is not None
    assert db.get(LogicalDataModel, model.id) is not None
    assert db.get(LogicalEntity, entity.id) is not None


def test_rejects_non_admin_and_missing_source(world) -> None:
    # Waiting for a competing change does not bypass permission or existence checks.
    db, actor, source, _other, assets = world
    source_id = source.id
    with pytest.raises(HTTPException) as forbidden:
        deletion_service.delete_source_system(source_id, db, User(role="guest"))
    assert forbidden.value.status_code == 403
    with pytest.raises(HTTPException) as missing:
        deletion_service.delete_source_system(2**31 - 1, db, actor)
    assert missing.value.status_code == 404
    assert db.get(Asset, assets[0].id) is not None


def test_deletion_waits_for_configuration_then_cancels_jobs(world, monkeypatch) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from sqlalchemy.orm import sessionmaker

    from app.core.database.locks import AdvisoryLock

    db, actor, source, _other, assets = world
    source_id, actor_id, asset_id = source.id, actor.id, assets[0].id
    run = SourceSystemSyncRun(source_system_id=source_id, trigger_type="manual")
    db.add(run)
    db.commit()
    run_id = run.id
    factory = sessionmaker(bind=db.get_bind())
    contended = Event()
    acquire = AdvisoryLock.acquire

    def observe_acquisition(connection, name):
        lock = acquire(connection, name)
        if lock is None:
            contended.set()
        return lock

    def delete_after_configuration():
        with factory() as request:
            deletion_service.delete_source_system(
                source_id, request, request.get_one(User, actor_id)
            )

    monkeypatch.setattr(AdvisoryLock, "acquire", observe_acquisition)
    # A real competing PostgreSQL session holds the fence while the deletion request arrives.
    with ThreadPoolExecutor(max_workers=1) as pool:
        with source_execution_lock(db, source_id):
            deletion = pool.submit(delete_after_configuration)
            assert contended.wait(5)
            assert not deletion.done()
        deletion.result(timeout=10)

    db.expire_all()
    assert db.get(SourceSystem, source_id) is None
    assert db.get(SourceSystemSyncRun, run_id) is None
    assert db.get(Asset, asset_id) is None


def test_rolls_back_cleanup_when_a_later_step_fails(world, monkeypatch) -> None:
    # A failure after deleting a relationship must restore both the link and its Source system.
    db, actor, source, _other, assets = world
    source_id = source.id
    tag = Tag(name=uuid4().hex, slug=uuid4().hex)
    db.add(tag)
    db.flush()
    assignment = TagAssignment(
        tag_id=tag.id,
        entity_type="data_asset",
        entity_id=assets[0].id,
        assigned_by=actor.id,
    )
    db.add(assignment)
    db.commit()
    original = deletion_service._remove

    def fail_at_asset(session, model, condition):
        # Simulate a later database failure after the tag relationship has already been removed.
        if model is Asset:
            raise RuntimeError("simulated cleanup failure")
        original(session, model, condition)

    monkeypatch.setattr(deletion_service, "_remove", fail_at_asset)
    with pytest.raises(RuntimeError, match="simulated cleanup failure"):
        deletion_service.delete_source_system(source_id, db, actor)
    db.expire_all()
    assert db.get(SourceSystem, source_id) is not None
    assert db.get(TagAssignment, assignment.id) is not None
    assert db.get(Asset, assets[0].id) is not None


def test_published_membership_guards_allow_only_source_removal(world) -> None:
    # Immutable publications survive while their live Asset memberships can be removed with a source.
    from sqlalchemy import delete
    from sqlalchemy.exc import DBAPIError

    from app.data_products.model import DataProductRelease
    from tests.publication_fixture import publish_fixture

    db, actor, _source, _other, _assets = world
    domain = Domain(
        name=uuid4().hex, description="Published context", functional_owner_id=actor.id
    )
    db.add(domain)
    db.flush()
    product = DataProduct(
        name=uuid4().hex,
        definition="Published output",
        type="subject-oriented",
        update_frequency="daily",
        domain_id=domain.id,
        data_product_owner_id=actor.id,
        certification_status=False,
    )
    db.add(product)
    db.flush()
    release = publish_fixture(db, product, actor=actor)
    db.commit()
    asset = db.scalars(
        select(Asset)
        .join(DataProductAsset, DataProductAsset.asset_id == Asset.id)
        .where(DataProductAsset.data_product_id == product.id)
    ).one()
    source_id = asset.source_system_id
    assert source_id is not None
    # Ordinary physical deletion remains blocked after the new migration.
    with pytest.raises(DBAPIError, match="published_product_asset_removal_forbidden"):
        db.execute(delete(Asset).where(Asset.id == asset.id))
    db.rollback()
    deletion_service.delete_source_system(source_id, db, actor)
    db.expire_all()
    assert db.get(DataProduct, product.id) is not None
    assert (
        db.scalar(
            select(DataProductRelease.id).where(
                DataProductRelease.data_product_id == product.id,
                DataProductRelease.version == release.version,
            )
        )
        is not None
    )
    assert (
        db.scalar(
            select(DataProductAsset.id).where(
                DataProductAsset.data_product_id == product.id
            )
        )
        is None
    )


def test_removes_published_policies_reservations_and_container_cycles(world) -> None:
    # Operational history and its cyclic pointers are released only as part of deleting their source.
    from app.application_domains.model import ApplicationDomain
    from app.source_systems.filter_group_model import (
        FilterGroup,
        FilterGroupMember,
        FilterGroupPolicy,
    )
    from app.source_systems.model import (
        SourceSystemConnection,
        SourceSystemSyncSchedule,
    )
    from app.source_systems.scan_model import (
        DiscoveredContainer,
        ScanPolicy,
        ScanScopeRule,
    )

    db, actor, source, _other, assets = world
    source_id = source.id
    application = ApplicationDomain(
        name=uuid4().hex,
        description="Application scope",
        application_domain_owner_id=actor.id,
    )
    db.add(application)
    db.flush()
    policy = ScanPolicy(source_system_id=source_id, version=1, author_id=actor.id)
    group = FilterGroup(
        source_system_id=source_id,
        name="Delegated group",
        source_rule_key=str(uuid4()),
        author_id=actor.id,
    )
    db.add_all([policy, group])
    db.flush()
    rule = ScanScopeRule(
        source_system_id=source_id,
        policy_id=policy.id,
        name="Inventory",
        kind="database",
        match="exact",
        pattern="catalogue",
        action="include",
    )
    delegated = FilterGroupPolicy(
        source_system_id=source_id,
        group_id=group.id,
        version=1,
        group_revision=1,
        settings={},
        author_id=actor.id,
        status="published",
    )
    reservation = FilterGroupMember(
        source_system_id=source_id,
        group_id=group.id,
        user_id=actor.id,
        author_id=actor.id,
    )
    db.add_all([rule, delegated, reservation])
    db.flush()
    policy.status = "published"
    db.flush()
    source.active_scan_policy_id = policy.id
    group.active_policy_id = delegated.id
    run = SourceSystemSyncRun(
        source_system_id=source_id,
        trigger_type="manual",
        status="succeeded",
        scan_policy_id=policy.id,
    )
    db.add(run)
    db.flush()
    now = datetime.now(UTC).replace(tzinfo=None)
    parent = DiscoveredContainer(
        source_system_id=source_id,
        kind="database",
        name="catalogue",
        canonical_identity="database:catalogue",
        qualified_name="catalogue",
        first_seen_at=now,
        last_seen_at=now,
        discovery_run_id=run.id,
        imported_asset_id=assets[0].id,
    )
    db.add(parent)
    db.flush()
    child = DiscoveredContainer(
        source_system_id=source_id,
        parent_id=parent.id,
        kind="schema",
        name="dbo",
        canonical_identity="schema:catalogue.dbo",
        qualified_name="catalogue.dbo",
        first_seen_at=now,
        last_seen_at=now,
        discovery_run_id=run.id,
    )
    connection = SourceSystemConnection(
        source_system_id=source_id,
        connector_type="mysql",
        host="test.invalid",
        port=3306,
        username="test",
    )
    schedule = SourceSystemSyncSchedule(source_system_id=source_id)
    db.add_all([child, connection, schedule])
    db.commit()
    deletion_service.delete_source_system(source_id, db, actor)
    db.expire_all()
    for model in (
        ScanPolicy,
        ScanScopeRule,
        FilterGroup,
        FilterGroupPolicy,
        FilterGroupMember,
        DiscoveredContainer,
        SourceSystemConnection,
        SourceSystemSyncSchedule,
    ):
        assert (
            db.scalar(select(model.id).where(model.source_system_id == source_id))
            is None
        )


@pytest.mark.parametrize("retain_assets", [False, True])
def test_http_delete_requires_admin_and_cancels_queued_jobs(
    world, retain_assets
) -> None:
    # A confirmed Administrator deletion also stops queued jobs without requiring a second request.
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.main import app

    db, actor, source, _other, _assets = world
    source_id = source.id
    client = TestClient(app)

    def database() -> Generator[Session, None, None]:
        # Each HTTP request owns a separate session in this disposable catalogue.
        with Session(db.get_bind()) as request_db:
            yield request_db

    app.dependency_overrides[get_db] = database
    try:
        assert (
            client.delete(
                f"/source-systems/{source_id}/permanent?retain_assets={str(retain_assets).lower()}"
            ).status_code
            == 401
        )
        app.dependency_overrides[get_current_user] = lambda: User(role="guest")
        assert (
            client.delete(
                f"/source-systems/{source_id}/permanent?retain_assets={str(retain_assets).lower()}"
            ).status_code
            == 403
        )
        app.dependency_overrides[get_current_user] = lambda: actor
        assert client.delete("/source-systems/2147483647/permanent").status_code == 404
        run = SourceSystemSyncRun(
            source_system_id=source_id, trigger_type="manual", status="queued"
        )
        db.add(run)
        db.commit()
        assert (
            client.delete(
                f"/source-systems/{source_id}/permanent?retain_assets=invalid"
            ).status_code
            == 422
        )
        response = client.delete(
            f"/source-systems/{source_id}/permanent?retain_assets={str(retain_assets).lower()}"
        )
        assert response.status_code == 204
        assert response.content == b""
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("retain_assets", [False, True])
def test_removes_all_asset_batches(world, retain_assets) -> None:
    # Large catalogues must remove the final partial batch as well as scan-hidden and missing Assets.
    db, actor, source, _other, assets = world
    source_id = source.id
    db.add_all(
        Asset(
            name=f"Imported {number}",
            asset_type_id=assets[0].asset_type_id,
            source_system_id=source_id,
            status="missing",
        )
        for number in range(501)
    )
    db.commit()
    retained_ids = list(
        db.scalars(
            select(Asset.id)
            .where(Asset.source_system_id == source_id)
            .execution_options(include_excluded_assets=True)
        )
    )
    deletion_service.delete_source_system(
        source_id, db, actor, retain_assets=retain_assets
    )
    if retain_assets:
        assert (
            db.scalar(
                select(func.count())
                .select_from(Asset)
                .where(Asset.source_system_id.is_(None), Asset.id.in_(retained_ids))
            )
            == 503
        )
    assert (
        db.scalar(
            select(func.count())
            .select_from(Asset)
            .where(Asset.source_system_id == source_id)
            .execution_options(include_excluded_assets=True)
        )
        == 0
    )


@pytest.mark.parametrize("retain_assets", [False, True])
def test_cancels_all_jobs_and_fences_running_workers_before_cleanup(
    world, retain_assets
) -> None:
    # Source deletion remains audited; cancelled operational runs create no audit records.
    from sqlalchemy.orm import sessionmaker

    from app.source_systems.execution_lease import LeaseLost, fenced_run
    from app.source_systems.sync_service import _claim

    db, actor, source, other, assets = world
    source_id, other_id, kept_asset_id = source.id, other.id, assets[-1].id
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    running = SourceSystemSyncRun(source_system_id=source_id, trigger_type="manual")
    db.add(running)
    db.commit()
    run_id = running.id
    lease = _claim(run_id, factory)
    queued = SourceSystemSyncRun(source_system_id=source_id, trigger_type="scheduled")
    second_running = SourceSystemSyncRun(
        source_system_id=source_id, trigger_type="api", status="running"
    )
    other_run = SourceSystemSyncRun(source_system_id=other_id, trigger_type="manual")
    db.add_all([queued, second_running, other_run])
    db.commit()
    cancelled_ids = [run_id, queued.id, second_running.id]
    other_run_id = other_run.id

    deletion_service.delete_source_system(
        source_id, db, actor, retain_assets=retain_assets
    )
    db.expire_all()
    assert db.get(SourceSystem, source_id) is None
    assert db.get(SourceSystem, other_id) is not None
    assert db.get(Asset, kept_asset_id) is not None
    assert db.get(SourceSystemSyncRun, other_run_id).status == "queued"
    for identity in cancelled_ids:
        assert db.get(SourceSystemSyncRun, identity) is None
        receipts = db.scalars(
            select(AuditRecord).where(
                AuditRecord.object_type == "source_system_sync_run",
                AuditRecord.object_id == str(identity),
                AuditRecord.operation == "update",
            )
        ).all()
        assert receipts == []
    with factory() as worker, pytest.raises(LeaseLost):
        fenced_run(worker, lease)
    # Keep unrelated test jobs out of later queue-poll scenarios without affecting their source.
    db.get_one(SourceSystemSyncRun, other_run_id).status = "failed"
    db.commit()


def test_failed_deletion_restores_cancelled_job_ownership(world, monkeypatch) -> None:
    # A later cleanup failure rolls back cancellation and keeps the original worker lease usable.
    from sqlalchemy.orm import sessionmaker

    from app.source_systems.execution_lease import fenced_run
    from app.source_systems.sync_service import _claim

    db, actor, source, _other, _assets = world
    source_id = source.id
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    run = SourceSystemSyncRun(source_system_id=source_id, trigger_type="manual")
    db.add(run)
    db.commit()
    run_id = run.id
    lease = _claim(run_id, factory)
    original = deletion_service._remove

    def fail_at_asset(session, model, condition):
        # Force rollback after cancellation, before the catalogue can be removed.
        if model is Asset:
            raise RuntimeError("simulated cleanup failure")
        original(session, model, condition)

    monkeypatch.setattr(deletion_service, "_remove", fail_at_asset)
    with pytest.raises(RuntimeError, match="simulated cleanup failure"):
        deletion_service.delete_source_system(source_id, db, actor)
    db.expire_all()
    restored = db.get_one(SourceSystemSyncRun, run_id)
    assert restored.status == "running" and restored.lease_token == lease.token
    assert not db.get_one(SourceSystem, source_id).is_deleting
    # Release the observing read before a separate worker validates the restored ownership.
    db.rollback()
    with factory() as worker:
        assert fenced_run(worker, lease).id == run_id


def test_worker_reading_metadata_unwinds_after_source_deletion(
    world, monkeypatch
) -> None:
    # A real scan paused during remote reading cannot recreate Assets when its source is deleted.
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from pydantic import SecretStr
    from sqlalchemy.orm import sessionmaker

    from app.connectors import ConnectorRegistry
    from app.connectors.models import DiscoveredAsset, DiscoveryBatch
    from app.connectors.mysql.mapping import MySQLSyncPolicy, qualified_name
    from app.source_systems import sync_service
    from app.source_systems.model import SourceSystemConnection
    from tests.source_systems.test_sync_orchestration_mysql import FakeConnector

    db, actor, source, _other, _assets = world
    source_id, source_code = source.id, source.code
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    run = SourceSystemSyncRun(source_system_id=source_id, trigger_type="manual")
    connection = SourceSystemConnection(
        source_system_id=source_id,
        connector_type="mysql",
        host="fixture.invalid",
        port=3306,
        username="fixture",
        encrypted_password="synthetic",
        is_enabled=True,
    )
    db.add_all([run, connection])
    db.commit()
    run_id = run.id
    entered, resume, closed = Event(), Event(), Event()
    monkeypatch.setattr(
        sync_service, "decrypt_password", lambda _ciphertext: SecretStr("synthetic")
    )

    def discovery(_scope):
        # Pause without holding a database transaction, matching connector discovery behavior.
        try:
            entered.set()
            assert resume.wait(15), "bounded source-read synchronization timed out"
            yield DiscoveryBatch(
                assets=(
                    DiscoveredAsset(
                        asset_type_code="table",
                        name="late",
                        external_qualified_name=qualified_name(
                            source_code, "catalogue", "late"
                        ),
                    ),
                ),
                is_complete=True,
            )
        finally:
            closed.set()

    registry = ConnectorRegistry()
    registry.register(
        "mysql",
        lambda **_kwargs: FakeConnector(discovery),
        sync_policy_factory=MySQLSyncPolicy,
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        execution = pool.submit(
            sync_service.run_source_system_sync,
            run_id,
            registry=registry,
            session_factory=factory,
        )
        try:
            assert entered.wait(15), "worker did not reach remote metadata reading"
            deletion_service.delete_source_system(source_id, db, actor)
        finally:
            resume.set()
        with pytest.raises(HTTPException) as removed:
            execution.result(timeout=15)
        assert removed.value.status_code == 409
    assert closed.is_set()
    assert (
        db.scalar(
            select(Asset.id)
            .where(Asset.source_system_id == source_id)
            .execution_options(include_excluded_assets=True)
        )
        is None
    )


def test_queue_poll_handles_job_deleted_between_selection_and_claim(
    world, monkeypatch
) -> None:
    # Removing a selected queued job is an expected race and must not stop the background worker.
    from sqlalchemy.orm import sessionmaker

    from app.source_systems import jobs, sync_service

    db, actor, source, _other, _assets = world
    source_id = source.id
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    run = SourceSystemSyncRun(source_system_id=source_id, trigger_type="manual")
    db.add(run)
    db.commit()
    run_id = run.id
    monkeypatch.setattr(jobs, "SessionLocal", factory)

    def delete_before_claim(selected_id):
        # Reproduce deletion after polling sees a run but before it acquires ownership.
        assert selected_id == run_id
        deletion_service.delete_source_system(source_id, db, actor)
        sync_service.run_source_system_sync(selected_id, session_factory=factory)

    monkeypatch.setattr(jobs, "run_source_system_sync", delete_before_claim)
    assert jobs.process_next_sync() is False


def test_deletion_waits_for_current_write_and_removes_its_committed_assets(
    world,
) -> None:
    # A batch already saving metadata may finish, but deletion must include its newly committed Assets.
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    from threading import Event

    from sqlalchemy.orm import sessionmaker

    from app.source_systems.execution_lease import fenced_run
    from app.source_systems.sync_service import _claim

    db, actor, source, _other, assets = world
    source_id, asset_type_id = source.id, assets[0].asset_type_id
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    run = SourceSystemSyncRun(source_system_id=source_id, trigger_type="manual")
    db.add(run)
    db.commit()
    lease = _claim(run.id, factory)
    entered = Event()

    def remove_source():
        # Authentication can open a read snapshot before deletion obtains the Source lock.
        with factory() as deletion_db:
            deletion_db.scalar(
                select(Asset.id).where(Asset.source_system_id == source_id).limit(1)
            )
            entered.set()
            deletion_service.delete_source_system(source_id, deletion_db, actor)

    with factory() as writer:
        fenced_run(writer, lease)
        writer.add(
            Asset(
                name="Last committed worker batch",
                asset_type_id=asset_type_id,
                source_system_id=source_id,
            )
        )
        writer.flush()
        with ThreadPoolExecutor(max_workers=1) as pool:
            removal = pool.submit(remove_source)
            try:
                assert entered.wait(15)
                with pytest.raises(TimeoutError):
                    removal.result(timeout=0.1)
            finally:
                # Deletion can acquire the Source lock only once this safe metadata unit commits.
                writer.commit()
            removal.result(timeout=15)
    db.rollback()
    db.expire_all()
    assert db.get(SourceSystem, source_id) is None
    assert (
        db.scalar(
            select(Asset.id)
            .where(Asset.source_system_id == source_id)
            .execution_options(include_excluded_assets=True)
        )
        is None
    )


@pytest.mark.parametrize("retain_assets", [False, True])
def test_retention_releases_policy_references_and_preserves_asset_history(
    world, retain_assets
) -> None:
    # Discovered and scan-excluded Assets retain their identity and domain after Source removal.
    from app.assets.history_model import AssetHistory
    from app.assets.history_service import finalize_history_unit, stage_existing_many
    from app.source_systems.scan_model import DiscoveredContainer, ScanPolicy

    db, actor, source, _other, assets = world
    domain = Domain(
        name=uuid4().hex, description="Retained domain", functional_owner_id=actor.id
    )
    db.add(domain)
    db.flush()
    source.data_domain_id = domain.id
    policy = ScanPolicy(source_system_id=source.id, version=1, author_id=actor.id)
    db.add(policy)
    db.flush()
    now = datetime.now(UTC).replace(tzinfo=None)
    container = DiscoveredContainer(
        source_system_id=source.id,
        kind="database",
        name="inventory",
        canonical_identity="database:inventory",
        qualified_name="inventory",
        first_seen_at=now,
        last_seen_at=now,
        imported_asset_id=assets[0].id,
    )
    db.add(container)
    db.flush()
    stage_existing_many(db, assets[:2])
    for asset in assets[:2]:
        asset.origin = "discovered"
        asset.external_id = f"provider-{asset.id}"
        asset.assignment_resolved_at = None
        asset.discovery_container_id = container.id
        asset.assignment_policy_id = policy.id
    finalize_history_unit(db)
    db.commit()
    source_id, asset_ids = source.id, [asset.id for asset in assets[:2]]
    prior_history = list(
        db.scalars(select(AssetHistory.id).where(AssetHistory.asset_id.in_(asset_ids)))
    )
    deletion_service.delete_source_system(
        source_id, db, actor, retain_assets=retain_assets
    )
    db.expire_all()
    assert db.get(SourceSystem, source_id) is None
    assert (
        db.scalar(
            select(DiscoveredContainer.id).where(
                DiscoveredContainer.source_system_id == source_id
            )
        )
        is None
    )
    if retain_assets:
        for identity in asset_ids:
            retained = db.get_one(Asset, identity)
            assert retained.origin == "manual"
            assert retained.source_system_id is None
            assert retained.effective_domain_id == domain.id
            assert retained.assignment_policy_id is None
            assert retained.discovery_container_id is None
            assert retained.external_id == f"provider-{identity}"
        assert all(
            db.get(AssetHistory, identity) is not None for identity in prior_history
        )
        assert db.scalar(
            select(func.count())
            .select_from(AssetHistory)
            .where(AssetHistory.asset_id.in_(asset_ids))
        ) > len(prior_history)
    else:
        assert all(db.get(Asset, identity) is None for identity in asset_ids)


def test_failed_retention_restores_source_assets_and_history(
    world, monkeypatch
) -> None:
    # A failure after detaching Assets must roll back their history and Source association together.
    from app.assets.history_model import AssetHistory

    db, actor, source, _other, assets = world
    source_id, asset_id = source.id, assets[0].id
    original = deletion_service._remove

    def fail_at_source(session, model, condition):
        # Fail only after all Asset changes have been prepared.
        if model is SourceSystem:
            raise RuntimeError("simulated source cleanup failure")
        original(session, model, condition)

    monkeypatch.setattr(deletion_service, "_remove", fail_at_source)
    with pytest.raises(RuntimeError, match="simulated source cleanup failure"):
        deletion_service.delete_source_system(source_id, db, actor, retain_assets=True)
    db.expire_all()
    assert db.get_one(Asset, asset_id).source_system_id == source_id
    assert not db.get_one(SourceSystem, source_id).is_deleting
    assert (
        db.scalar(select(AssetHistory.id).where(AssetHistory.asset_id == asset_id))
        is None
    )
