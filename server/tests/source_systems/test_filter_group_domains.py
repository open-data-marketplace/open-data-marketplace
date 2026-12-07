"""Domain filters follow all published Unity Catalog mappings, independent of mapping identity."""

from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.source_systems import filter_group_service as service
from app.source_systems.filter_group_schemas import (
    DelegationSnapshot,
    GroupInput,
    GroupSnapshot,
)
from app.source_systems.scan_evaluator import EvaluationPolicy, evaluate
from app.source_systems.scan_schemas import FilterGroupPolicyInput, GroupFilterInput
from tests.source_systems.test_filter_groups import chain, source
from tests.source_systems.test_scan_policy_mysql import world as world


def test_domain_filters_cover_multiple_mappings_and_follow_reassignment():
    # Separate mapping groups in the same Domain share exclusions, including future catalogs.
    first = source("bank_*", 7)
    second = source("loans_*", 7, str(uuid4()))
    settings = first.model_copy(
        update={
            "scope_rules": first.scope_rules + second.scope_rules,
            "domain_rules": first.domain_rules + second.domain_rules,
        }
    )
    overlay = FilterGroupPolicyInput(
        scope_rules=[
            GroupFilterInput(
                name="Exclude test schemas",
                kind="schema",
                match="glob",
                pattern="test_*",
                action="exclude",
            )
        ]
    )
    snapshot = DelegationSnapshot(
        source_policy_id=1,
        source_domain_id=None,
        groups=[
            GroupSnapshot(
                group_id=4,
                active=True,
                revision=1,
                domain_id=7,
                policy_id=2,
                settings=overlay,
            ),
        ],
    )
    policy = EvaluationPolicy(settings, delegation=snapshot, catalog_opt_in=True)
    for name in ("bank_a", "loans_new"):
        decision = evaluate(policy, chain(name, "test_private"), None)
        assert decision.filter_group_id == 4
        assert decision.domain_id == 7
        assert not decision.eligible
        assert evaluate(policy, chain(name, "public"), None).eligible
    # Moving one mapping to a different Domain immediately removes its former Domain's filters.
    moved = settings.model_copy(
        update={
            "domain_rules": [
                settings.domain_rules[0],
                settings.domain_rules[1].model_copy(update={"domain_id": 8}),
            ]
        }
    )
    decision = evaluate(
        replace(policy, settings=moved), chain("loans_new", "test_private"), None
    )
    assert decision.eligible
    assert decision.domain_id == 8
    assert decision.filter_group_id is None


def test_domain_filter_does_not_admit_unmapped_catalogs():
    # Source defaults and Domain filters cannot grant scan admission to unknown catalogs.
    policy = EvaluationPolicy(
        source("bank_*", 7),
        catalog_opt_in=True,
        delegation=DelegationSnapshot(
            source_policy_id=1,
            source_domain_id=7,
            groups=[
                GroupSnapshot(
                    group_id=4,
                    active=True,
                    revision=1,
                    domain_id=7,
                    policy_id=None,
                    settings=None,
                ),
            ],
        ),
    )
    decision = evaluate(policy, chain("unmapped", "public"), 7)
    assert not decision.eligible
    assert decision.filter_group_id is None


def test_unity_catalog_requires_domain_identity(monkeypatch):
    # A legacy mapping-group identifier cannot create a Unity Catalog Filter Group through the API.
    from contextlib import contextmanager
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    @contextmanager
    def mutation(*args, **kwargs):
        # Isolate authorization and transaction setup to exercise the service's input boundary.
        yield SimpleNamespace(source_type="unity_catalog", data_domain_id=None)

    monkeypatch.setattr(service, "source_for", lambda *a: None)
    monkeypatch.setattr(service, "can_manage_source_system", lambda *a: True)
    monkeypatch.setattr(service, "mutation", mutation)
    with pytest.raises(HTTPException, match="Choose a Data Domain"):
        service.manage_group(
            MagicMock(),
            MagicMock(),
            1,
            GroupInput(name="Legacy", source_rule_key=str(uuid4())),
        )


@pytest.fixture
def domain_world(world):
    # Discover two separately mapped catalogs in one Data Domain and an unmapped catalog.
    from app.assets.service import _utcnow
    from app.source_systems.scan_model import DiscoveredContainer
    from tests.source_systems.test_scan_policy_mysql import apply, draft

    db, factory, admin, source_record, domains = world
    source_record.source_type = "unity_catalog"
    source_record.data_domain_id = None
    db.commit()
    first = source("bank_*", domains[0].id)
    second = source("loans_*", domains[0].id, str(uuid4()))
    settings = first.model_copy(
        update={
            "scope_rules": first.scope_rules + second.scope_rules,
            "domain_rules": first.domain_rules + second.domain_rules,
        }
    )
    apply(world, draft(world, settings))
    for name in ("bank_a", "loans_b", "unmapped"):
        identity = f"unity_catalog://{source_record.code}/{name}"
        db.add(
            DiscoveredContainer(
                source_system_id=source_record.id,
                kind="catalog",
                name=name,
                canonical_identity=identity,
                qualified_name=identity,
                first_seen_at=_utcnow(),
                last_seen_at=_utcnow(),
                enumeration_complete=True,
            )
        )
    db.commit()
    return world


def test_domain_group_creation_uniqueness_and_catalog_overview(domain_world):
    # One Domain aggregates separate mappings; a duplicate group is rejected even when disabled.
    db, _, admin, source_record, domains = domain_world
    scopes = service.source_rules(db, source_record)
    assert [scope.domain_id for scope in scopes] == [domains[0].id]
    assert len(scopes[0].rules) == 2
    group = service.manage_group(
        db,
        admin,
        source_record.id,
        GroupInput(domain_id=domains[0].id),
    )
    assert group.name == domains[0].name
    assert group.scope_count == 2
    assert group.domain_id == domains[0].id
    assert group.source_rule_key is None
    page = service.decisions(db, admin, source_record.id, group.id, None, 0, 100)
    assert {item.container.name for item in page.items} == {"bank_a", "loans_b"}
    with pytest.raises(HTTPException) as duplicate:
        service.manage_group(
            db,
            admin,
            source_record.id,
            GroupInput(name="Duplicate", domain_id=domains[0].id, active=False),
        )
    assert duplicate.value.status_code == 409
    with pytest.raises(HTTPException) as unmapped:
        service.manage_group(
            db,
            admin,
            source_record.id,
            GroupInput(name="No catalogs", domain_id=domains[1].id),
        )
    assert unmapped.value.status_code == 422


def test_catalog_mapping_changes_update_domain_group_scope(domain_world):
    # Moving catalogs between Domains updates group authority without changing the group's identity.
    from app.source_systems.scan_model import ScanPolicy
    from app.source_systems.scan_service import policy_settings
    from tests.source_systems.test_scan_policy_mysql import apply, draft

    db, _, admin, source_record, domains = domain_world
    group = service.manage_group(
        db,
        admin,
        source_record.id,
        GroupInput(name="Bank filters", domain_id=domains[0].id),
    )
    active = db.get_one(ScanPolicy, source_record.active_scan_policy_id)
    settings = policy_settings(db, active, compose=False).settings
    settings.domain_rules[1].domain_id = domains[1].id
    apply(domain_world, draft(domain_world, settings))
    page = service.decisions(db, admin, source_record.id, group.id, None, 0, 100)
    assert {item.container.name for item in page.items} == {"bank_a"}


def test_domain_name_is_derived_and_follows_domain_renames(domain_world):
    # API-supplied names cannot replace the Domain label, and later renames remain visible.
    db, _, admin, source_record, domains = domain_world
    group = service.manage_group(
        db, admin, source_record.id, GroupInput(name="Ignored", domain_id=domains[0].id)
    )
    assert group.name == domains[0].name
    domains[0].name = "Renamed Banking"
    db.commit()
    stored = db.get_one(service.FilterGroup, group.id)
    assert (
        service.read_group(db, admin, source_record, stored).name == "Renamed Banking"
    )


def test_distinct_domains_can_use_the_same_derived_name(domain_world):
    # Repeated labels in separate hierarchy branches must not prevent independent Domain groups.
    from app.source_systems.scan_model import ScanPolicy
    from app.source_systems.scan_service import policy_settings
    from tests.source_systems.test_scan_policy_mysql import apply, draft

    db, _, admin, source_record, domains = domain_world
    domains[1].name = domains[0].name
    db.commit()
    settings = policy_settings(
        db, db.get_one(ScanPolicy, source_record.active_scan_policy_id), compose=False
    ).settings
    settings.domain_rules[1].domain_id = domains[1].id
    apply(domain_world, draft(domain_world, settings))
    first = service.manage_group(
        db, admin, source_record.id, GroupInput(domain_id=domains[0].id)
    )
    second = service.manage_group(
        db, admin, source_record.id, GroupInput(domain_id=domains[1].id)
    )
    assert first.id != second.id
    assert first.name == second.name == domains[0].name
