"""Contribution restrictions add to existing authority without changing catalogue reads."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.authorization.contribution_catalogue import (
    CONTRIBUTION_RULES,
)
from app.authorization.contribution_catalogue import (
    ContributionAction as A,
)
from app.authorization.contribution_catalogue import (
    ContributionGroup as G,
)
from app.authorization.contribution_catalogue import (
    ContributionSubject as S,
)
from app.authorization.contributions import (
    ContributionScope,
    contribution_decision,
    require_contribution,
    resource_contribution_scope,
    resource_transition_scopes,
    term_asset_mapping_scope,
    term_destination_scope,
)
from app.authorization.principal import AgentPrincipal, ApplicationPrincipal
from app.business_rules.model import BusinessRule
from app.business_terms.models.term import BusinessTerm
from app.business_values.model import BusinessValue
from app.critical_data_elements.model import CriticalDataElement
from app.data_issues.model import DataIssue
from app.data_products.model import DataProduct
from app.data_quality.model import DataQualityCheck
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.domains.feature_scope import (
    DomainFeatureScope,
    DomainFeatureScopeChange,
    DomainFeatureScopeUpdate,
    FeatureScopeValues,
    read_feature_scopes,
    update_feature_scopes,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.logical_data_models.model import LogicalDataModel
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User


@pytest.fixture
def catalogue(migration_catalogue):
    # Use an independently migrated PostgreSQL schema; never alter application or production catalogues.
    engine, _ = migration_catalogue
    with Session(engine, expire_on_commit=False) as db:
        actor = User(
            username="policy-admin",
            email="policy@example.test",
            password="fixture",
            role="admin",
            is_disabled=False,
        )
        db.add(actor)
        db.flush()
        parent = Domain(name="Restricted", description="", functional_owner_id=actor.id)
        db.add(parent)
        db.flush()
        child = Domain(
            name="Child",
            description="",
            functional_owner_id=actor.id,
            parent_domain_id=parent.id,
        )
        db.add(child)
        db.add(
            DomainFeatureScope(
                domain_id=parent.id,
                **dict.fromkeys(FeatureScopeValues.model_fields, False),
            )
        )
        db.commit()
        yield db, actor, parent, child, engine


@pytest.mark.parametrize(
    "subject,group",
    [
        (S.GLOSSARY, G.GLOSSARY_BUSINESS_TERMS),
        (S.BUSINESS_TERM, G.GLOSSARY_BUSINESS_TERMS),
        (S.DATA_ASSET, G.CATALOGUE_FOUNDATION),
        (S.TAG_ASSIGNMENT, G.CATALOGUE_FOUNDATION),
        (S.CLASSIFICATION_ASSIGNMENT, G.CATALOGUE_FOUNDATION),
        (S.COLLECTION, G.BUSINESS_LOGICAL_MODELLING),
        (S.BUSINESS_OBJECT, G.BUSINESS_LOGICAL_MODELLING),
        (S.BUSINESS_ATTRIBUTE, G.BUSINESS_LOGICAL_MODELLING),
        (S.LOGICAL_MAPPING, G.BUSINESS_LOGICAL_MODELLING),
        (S.DATA_QUALITY_EXECUTION, G.QUALITY_REMEDIATION),
        (S.DATA_ISSUE, G.QUALITY_REMEDIATION),
        (S.DATA_PRODUCT, G.DELIVERY_CONSUMPTION),
        (S.CONTRACT_APPROVAL, G.DELIVERY_CONSUMPTION),
        (S.BUSINESS_RULE, G.QUALITY_REMEDIATION),
        (S.CRITICAL_DATA_ELEMENT, G.BUSINESS_LOGICAL_MODELLING),
    ],
)
def test_business_subjects_choose_their_own_groups(subject, group):
    # Shared tables and cross-group detail screens must not choose a group solely from an HTTP route.
    assert CONTRIBUTION_RULES[subject].group == group


def test_inventory_covers_every_subject_and_existing_setting():
    # Adding a business subject or changing a stored group requires an explicit policy review.
    assert set(CONTRIBUTION_RULES) == set(S)
    assert {f"{group.value}_enabled" for group in G} == set(
        FeatureScopeValues.model_fields
    )


def test_default_enabled_child_and_all_restricted_writes(catalogue):
    # Every inventoried content effect is checked; a restricted parent never restricts its child implicitly.
    db, actor, parent, child, _ = catalogue
    for subject, rule in CONTRIBUTION_RULES.items():
        for action in rule.writes:
            denied = contribution_decision(
                db,
                actor,
                authorized=True,
                action=action,
                scopes=[ContributionScope(subject, parent.id)],
            )
            assert not denied.allowed and denied.denial
            assert denied.denial.code == "DOMAIN_CONTRIBUTION_DISABLED"
            assert denied.denial.group == rule.group
            assert denied.denial.domain_id == parent.id
            assert contribution_decision(
                db,
                actor,
                authorized=True,
                action=action,
                scopes=[ContributionScope(subject, child.id)],
            ).allowed
    assert db.get(DomainFeatureScope, child.id) is None


@pytest.mark.parametrize(
    "actor",
    [
        User(id=1, role="admin", is_disabled=False),
        User(id=2, role="guest", is_disabled=False),
        AgentPrincipal(
            3, 4, "Agent", 5, "lead_data_steward", frozenset({"data_product_publish"})
        ),
        ApplicationPrincipal(
            6, 7, "Engineering", 5, frozenset({"data_product_publish"})
        ),
    ],
)
def test_no_principal_bypasses_a_disabled_group(catalogue, actor):
    # Explicit engineering grants and administrator roles do not override a domain's contribution settings.
    db, _, parent, _, _ = catalogue
    result = contribution_decision(
        db,
        actor,
        authorized=True,
        action=A.PUBLISH,
        scopes=[ContributionScope(S.DATA_PRODUCT, parent.id)],
    )
    assert (
        not result.allowed
        and result.denial
        and result.denial.code == "DOMAIN_CONTRIBUTION_DISABLED"
    )


@pytest.mark.parametrize(
    "authorized,disabled", [(False, False), (False, True), (True, True)]
)
def test_authority_is_required_before_configuration_lookup(authorized, disabled):
    # Capability denial must not reveal configuration or grant a disabled human account access.
    db = MagicMock()
    result = contribution_decision(
        db,
        User(role="admin", is_disabled=disabled),
        authorized=authorized,
        action=A.CREATE,
        scopes=[ContributionScope(S.DATA_PRODUCT, 999)],
    )
    assert not result.allowed and result.denial
    assert result.denial.code == "PERMISSION_REQUIRED"
    assert result.denial.domain_id is None and result.denial.group is None
    db.execute.assert_not_called()


def test_reads_diagnostics_and_named_safe_stops_keep_existing_permissions():
    # Paused contributions must not become a read-access restriction or prevent safely refusing work.
    db = MagicMock()
    actor = User(is_disabled=False)
    for subject in S:
        for action in [A.READ, A.VALIDATE]:
            assert contribution_decision(
                db,
                actor,
                authorized=True,
                action=action,
                scopes=[ContributionScope(subject, 123)],
            ).allowed
    for subject, action in [
        (S.CATALOG_SCAN, A.CANCEL),
        (S.CONTRACT_APPROVAL, A.REJECT),
        (S.LOGICAL_MAPPING, A.DECLINE),
        (S.TERM_ASSET_MAPPING, A.DECLINE),
    ]:
        assert contribution_decision(
            db,
            actor,
            authorized=True,
            action=action,
            scopes=[ContributionScope(subject, 123)],
        ).allowed
        assert not contribution_decision(
            db,
            actor,
            authorized=False,
            action=action,
            scopes=[ContributionScope(subject, 123)],
        ).allowed
    db.execute.assert_not_called()


def test_private_discard_needs_independent_proof_and_ordinary_deletes_stay_blocked(
    catalogue,
):
    # A shared draft or a record labelled 'draft' cannot acquire the private-discard exception.
    db, actor, parent, _, _ = catalogue
    scope = ContributionScope(S.CATALOG_EDITOR_DRAFT, parent.id)
    assert not contribution_decision(
        db, actor, authorized=True, action=A.DISCARD_DRAFT, scopes=[scope]
    ).allowed
    assert contribution_decision(
        db,
        actor,
        authorized=True,
        action=A.DISCARD_DRAFT,
        scopes=[scope],
        private_draft=True,
    ).allowed
    assert not contribution_decision(
        db,
        actor,
        authorized=False,
        action=A.DISCARD_DRAFT,
        scopes=[scope],
        private_draft=True,
    ).allowed
    assert not contribution_decision(
        db,
        actor,
        authorized=True,
        action=A.DELETE,
        scopes=[ContributionScope(S.DATA_PRODUCT, parent.id)],
        private_draft=True,
    ).allowed
    for subject in [
        S.BUSINESS_TERM,
        S.BUSINESS_OBJECT,
        S.BUSINESS_ATTRIBUTE,
        S.SCAN_POLICY,
    ]:
        # Working revisions and shared Scan Policies never acquire the private-buffer exception.
        assert not contribution_decision(
            db,
            actor,
            authorized=True,
            action=A.DISCARD_DRAFT,
            scopes=[ContributionScope(subject, parent.id)],
            private_draft=True,
        ).allowed
    with pytest.raises(ValueError, match="Unsupported"):
        contribution_decision(
            db,
            actor,
            authorized=True,
            action=A.CANCEL,
            scopes=[ContributionScope(S.DATA_PRODUCT, parent.id)],
        )


def test_missing_scope_is_not_default_configuration_and_null_is_explicit(catalogue):
    # Only supported enterprise/shared contexts accept null; missing positive IDs must fail closed.
    db, actor, _, _, _ = catalogue
    result = contribution_decision(
        db,
        actor,
        authorized=True,
        action=A.CREATE,
        scopes=[ContributionScope(S.DATA_PRODUCT, 999999)],
    )
    assert (
        not result.allowed
        and result.denial
        and result.denial.code == "DOMAIN_SCOPE_UNAVAILABLE"
    )
    for subject, action in [
        (S.CRITICAL_DATA_ELEMENT, A.CREATE),
        (S.LOGICAL_DATA_MODEL, A.IMPORT),
        (S.DATA_ASSET, A.CREATE),
    ]:
        assert contribution_decision(
            db,
            actor,
            authorized=True,
            action=action,
            scopes=[ContributionScope(subject, None)],
        ).allowed
    for domain_id in [None, 0, -1, True]:
        with pytest.raises(ValueError):
            ContributionScope(S.DATA_PRODUCT, domain_id)
    with pytest.raises(ValueError, match="requires its accountable"):
        contribution_decision(db, actor, authorized=True, action=A.CREATE, scopes=[])


def test_independent_groups_and_both_sides_of_moves_and_kind_changes(catalogue):
    # Source restrictions cannot be removed by rehoming content; proposed kinds and destinations are checked too.
    db, actor, parent, child, _ = catalogue
    scope = db.get(DomainFeatureScope, parent.id)
    scope.business_logical_modelling_enabled = True
    db.commit()
    term = BusinessTerm(glossary_id=9, kind="business_term")
    glossary = Glossary(id=9, domain_id=parent.id)
    # Resolve real parent ownership while leaving unrelated product fields outside this policy test.
    original_get = db.get

    def get(model, identity, **kwargs):
        return (
            glossary
            if model is Glossary and identity == 9
            else original_get(model, identity, **kwargs)
        )

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(db, "get", get)
        destination = term_destination_scope(db, 9, "business_object")
        assert contribution_decision(
            db, actor, authorized=True, action=A.EDIT, scopes=[destination]
        ).allowed
        assert not contribution_decision(
            db,
            actor,
            authorized=True,
            action=A.EDIT,
            scopes=resource_transition_scopes(db, term, destination),
        ).allowed
    product = DataProduct(domain_id=child.id)
    assert not contribution_decision(
        db,
        actor,
        authorized=True,
        action=A.EDIT,
        scopes=resource_transition_scopes(
            db, product, ContributionScope(S.DATA_PRODUCT, parent.id)
        ),
    ).allowed
    product.domain_id = parent.id
    assert not contribution_decision(
        db,
        actor,
        authorized=True,
        action=A.EDIT,
        scopes=resource_transition_scopes(
            db, product, ContributionScope(S.DATA_PRODUCT, child.id)
        ),
    ).allowed
    # Operational content follows its own group, including every target in a mixed batch.
    assert not contribution_decision(
        db,
        actor,
        authorized=True,
        action=A.INGEST,
        scopes=[
            ContributionScope(S.DATA_QUALITY_EXECUTION, child.id),
            ContributionScope(S.DATA_QUALITY_EXECUTION, parent.id),
        ],
    ).allowed
    assert not contribution_decision(
        db,
        actor,
        authorized=True,
        action=A.MATERIALIZE,
        scopes=[ContributionScope(S.CATALOG_SCAN, parent.id)],
    ).allowed


def test_http_denial_matches_capability_decision(catalogue):
    # Later HTTP and capability adapters can share one structured explanation without recomputing the policy.
    db, actor, parent, _, _ = catalogue
    scopes = [ContributionScope(S.DATA_PRODUCT, parent.id)]
    decision = contribution_decision(
        db, actor, authorized=True, action=A.PUBLISH, scopes=scopes
    )
    with pytest.raises(HTTPException) as error:
        require_contribution(
            db, actor, authorized=True, action=A.PUBLISH, scopes=scopes
        )
    assert error.value.status_code == 403
    assert decision.denial is not None
    assert error.value.detail == decision.denial.model_dump(
        mode="json", exclude_none=True
    )


def test_latest_flags_are_read_even_with_an_older_orm_object(catalogue):
    # A long-lived worker session cannot reuse a stale enabled/disabled flag from its ORM identity map.
    db, actor, parent, _, engine = catalogue
    stale = db.get(DomainFeatureScope, parent.id)
    with Session(engine) as other:
        current = other.get(DomainFeatureScope, parent.id)
        assert current is not None
        current.delivery_consumption_enabled = True
        other.commit()
    assert stale.delivery_consumption_enabled is False
    assert contribution_decision(
        db,
        actor,
        authorized=True,
        action=A.CREATE,
        scopes=[ContributionScope(S.DATA_PRODUCT, parent.id)],
    ).allowed


def test_write_guard_serializes_with_setting_changes(catalogue):
    # A checked contribution retains Domain locks until its owner commits, including default-enabled domains with no row.
    db, actor, _, child, engine = catalogue
    require_contribution(
        db,
        actor,
        authorized=True,
        action=A.CREATE,
        scopes=[ContributionScope(S.DATA_PRODUCT, child.id)],
    )
    with Session(engine) as other:
        other.execute(text("SET LOCAL lock_timeout = '100ms'"))
        row = next(
            row
            for row in read_feature_scopes(other, actor)
            if row.domain_id == child.id
        )
        with pytest.raises(OperationalError):
            update_feature_scopes(
                other,
                actor,
                DomainFeatureScopeUpdate(
                    changes=[
                        DomainFeatureScopeChange(
                            domain_id=child.id,
                            version=row.version,
                            settings=row.settings.model_copy(
                                update={"delivery_consumption_enabled": False}
                            ),
                        )
                    ]
                ),
            )
    db.rollback()
    assert db.get(DomainFeatureScope, child.id) is None


def test_resource_resolvers_follow_accountability_not_references_or_actor_domain():
    # Models are resolved by their actual ownership links, including different consumer/supplier domains.
    db = MagicMock()
    records = {
        (Glossary, 1): Glossary(id=1, domain_id=10),
        (UseCase, 2): UseCase(id=2, domain_id=20),
        (DataProduct, 3): DataProduct(id=3, domain_id=30),
        (Asset, 4): Asset(id=4, data_domain_id=40),
    }
    db.get.side_effect = lambda model, identity: records.get((model, identity))
    cases = [
        (DataProduct(domain_id=30), S.DATA_PRODUCT, 30),
        (UseCase(domain_id=20), S.USE_CASE, 20),
        (BusinessValue(use_case_id=2), S.BUSINESS_VALUE, 20),
        (
            DataUseContract(use_case_activity=UseCaseActivity(use_case_id=2)),
            S.DATA_USE_CONTRACT,
            20,
        ),
        (
            DataUseContractDataProduct(data_product_id=3, data_use_contract_id=99),
            S.CONTRACT_APPROVAL,
            30,
        ),
        (Glossary(domain_id=10, is_collection=False), S.GLOSSARY, 10),
        (Glossary(domain_id=10, is_collection=True), S.COLLECTION, 10),
        (BusinessTerm(glossary_id=1, kind="business_term"), S.BUSINESS_TERM, 10),
        (BusinessTerm(glossary_id=1, kind="business_object"), S.BUSINESS_OBJECT, 10),
        (
            BusinessTerm(glossary_id=1, kind="business_attribute"),
            S.BUSINESS_ATTRIBUTE,
            10,
        ),
        (DataQualityCheck(asset_id=4), S.DATA_QUALITY_CHECK, 40),
        (DataIssue(data_domain_id=50), S.DATA_ISSUE, 50),
        (BusinessRule(data_domain_id=60), S.BUSINESS_RULE, 60),
        (CriticalDataElement(data_domain_id=None), S.CRITICAL_DATA_ELEMENT, None),
        (
            LogicalDataModel(data_domain_id=None, application_domain_id=100),
            S.LOGICAL_DATA_MODEL,
            None,
        ),
    ]
    for resource, subject, domain_id in cases:
        assert resource_contribution_scope(db, resource) == ContributionScope(
            subject, domain_id
        )
    for kind, subject in [
        ("business_term", S.TERM_ASSET_MAPPING),
        ("business_object", S.BUSINESS_OBJECT_ASSET_MAPPING),
        ("business_attribute", S.BUSINESS_ATTRIBUTE_ASSET_MAPPING),
    ]:
        # Shared legacy mapping routes cannot let modelling concepts use foundation permissions.
        term = BusinessTerm(glossary_id=1, kind=kind)
        assert term_asset_mapping_scope(db, term) == ContributionScope(subject, 10)
    with pytest.raises(HTTPException) as missing:
        resource_contribution_scope(
            db, BusinessTerm(glossary_id=999, kind="business_term")
        )
    assert missing.value.status_code == 404
    # Explicit Asset overrides outrank stored catalog decisions, which outrank obsolete Source defaults.
    source = SourceSystem(id=8, data_domain_id=80)
    asset = Asset(
        source_system=source,
        assignment_mode="inherited",
        data_domain_id=41,
        effective_data_domain_id=42,
    )
    assert resource_contribution_scope(db, asset).domain_id == 41
    asset.data_domain_id = None
    asset.assignment_mode = "policy"
    assert resource_contribution_scope(db, asset).domain_id == 42
    asset.assignment_mode = "inherited"
    asset.assignment_resolved_at = None
    assert resource_contribution_scope(db, asset).domain_id == 80


def test_waiting_write_guard_sees_settings_committed_before_its_lock(catalogue):
    # A writer queued behind Settings must observe the newly disabled flag, not its earlier SQL snapshot.
    db, actor, _, child, engine = catalogue
    db.scalar(select(Domain.id).where(Domain.id == child.id).with_for_update())
    db.add(DomainFeatureScope(domain_id=child.id, delivery_consumption_enabled=False))
    db.flush()
    started = Event()
    backend_ids: list[int] = []

    def checked_writer():
        # Give this concurrent request an independent session and already-verified human identity.
        with Session(engine) as waiting:
            backend_id = waiting.scalar(text("SELECT pg_backend_pid()"))
            assert isinstance(backend_id, int)
            backend_ids.append(backend_id)
            started.set()
            return contribution_decision(
                waiting,
                User(id=actor.id, role="admin", is_disabled=False),
                authorized=True,
                action=A.CREATE,
                scopes=[ContributionScope(S.DATA_PRODUCT, child.id)],
                lock=True,
            )

    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(checked_writer)
        try:
            assert started.wait(5), "The competing contribution did not start"
            # Observe actual PostgreSQL lock contention before releasing the settings transaction.
            deadline = monotonic() + 5
            with engine.connect() as observer:
                while monotonic() < deadline:
                    state = observer.scalar(
                        text(
                            "SELECT wait_event_type FROM pg_stat_activity WHERE pid=:pid"
                        ),
                        {"pid": backend_ids[0]},
                    )
                    if state == "Lock":
                        break
                    sleep(0.01)
                else:
                    pytest.fail(
                        "The competing contribution did not wait for the settings lock"
                    )
            db.commit()
        finally:
            # Release the lock even if the contention probe fails, so the worker can terminate cleanly.
            db.rollback()
        decision = result.result(timeout=5)
    assert not decision.allowed and decision.denial
    assert decision.denial.code == "DOMAIN_CONTRIBUTION_DISABLED"
