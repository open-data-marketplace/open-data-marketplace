"""Independent metadata expectations for unsaved preview and worker exclusion agreement."""

from dataclasses import replace
from typing import Literal
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select

from app.assets.service import _utcnow
from app.source_systems import filter_group_service as service
from app.source_systems.filter_group_model import FilterGroupPolicy
from app.source_systems.filter_group_preview import preview_filter
from app.source_systems.filter_group_schemas import FilterPreviewInput, GroupDraftInput
from app.source_systems.scan_evaluator import evaluate
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.scan_schemas import (
    FilterGroupPolicyInput,
    GroupFilterInput,
)
from app.source_systems.scan_service import chain_for_name
from tests.source_systems.test_filter_groups_mysql import delegation as delegation
from tests.source_systems.test_filter_groups_mysql import parent_settings
from tests.source_systems.test_scan_policy_mysql import apply, draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.fixture
def inventory(delegation):
    # Known population: 40 temporary + 30 ordinary production tables, and one source-excluded test table.
    db, _, _, source, _, _, _, _, _, root = delegation
    now = _utcnow()
    rows = []
    for schema in ("production", "test_hidden"):
        identity = root.canonical_identity + "/" + schema
        rows.append(
            DiscoveredContainer(
                source_system_id=source.id,
                kind="schema",
                name=schema,
                canonical_identity=identity,
                qualified_name=identity,
                first_seen_at=now,
                last_seen_at=now,
                enumeration_complete=True,
            )
        )
        names = (
            (
                [f"tmp_{index:02}" for index in range(40)]
                + [f"kept_{index:02}" for index in range(30)]
            )
            if schema == "production"
            else ["kept_hidden"]
        )
        for name in names:
            path = identity + "/" + name
            rows.append(
                DiscoveredContainer(
                    source_system_id=source.id,
                    kind="table",
                    name=name,
                    canonical_identity=path,
                    qualified_name=path,
                    first_seen_at=now,
                    last_seen_at=now,
                    enumeration_complete=True,
                )
            )
    db.add_all(rows)
    db.commit()
    return delegation


def request(
    pattern="^tmp_.*",
    kind: Literal["catalog", "database", "schema", "table"] = "table",
    match: Literal["exact", "glob", "regex"] = "regex",
    **kwargs,
):
    # Candidate values are intentionally separate from persisted draft settings.
    return FilterPreviewInput(
        candidate=GroupFilterInput(
            name="Temporary tables", kind=kind, pattern=pattern, match=match
        ),
        **kwargs,
    )


def test_unsaved_preview_counts_samples_and_worker_agree(inventory):
    db, _, admin, source, domains, team, _, _, group_id, _ = inventory
    settings = parent_settings(str(uuid4()), domains[0].id)
    apply(
        (db, None, admin, source, domains),
        draft((db, None, admin, source, domains), settings),
    )
    before = db.scalar(select(func.count()).select_from(FilterGroupPolicy))
    result = preview_filter(db, team, source.id, group_id, request())
    assert (
        result.complete and result.excluded.count == 40 and result.included.count == 31
    )
    assert len(result.excluded.items) == 25 and len(result.included.items) == 25
    assert [row.identity for row in result.excluded.items] == sorted(
        row.identity for row in result.excluded.items
    )
    assert db.scalar(select(func.count()).select_from(FilterGroupPolicy)) == before
    # The same effective overlay is handed to scan-time evaluation, without retired source-level schema exclusions.
    policy = service.evaluation(db, source)
    assert policy.delegation is not None
    overlay = FilterGroupPolicyInput(scope_rules=[request().candidate])
    policy = replace(
        policy,
        delegation=policy.delegation.model_copy(
            update={
                "groups": [
                    item.model_copy(update={"settings": overlay})
                    for item in policy.delegation.groups
                ]
            }
        ),
    )
    rows = db.scalars(
        select(DiscoveredContainer).where(
            DiscoveredContainer.source_system_id == source.id,
            DiscoveredContainer.kind == "table",
        )
    ).all()
    assert (
        sum(
            not evaluate(
                policy,
                chain_for_name(source, row.qualified_name, row.kind),
                source.data_domain_id,
            ).eligible
            for row in rows
        )
        == 40
    )
    inherited = preview_filter(
        db, team, source.id, group_id, request("never", match="exact")
    )
    assert inherited.excluded.count == 0


def test_substitution_disabled_and_overlap_do_not_save(inventory):
    db, _, _, source, _, team, _, _, group_id, _ = inventory
    saved = service.save_policy(
        db,
        team,
        source.id,
        group_id,
        GroupDraftInput(
            settings=FilterGroupPolicyInput(
                scope_rules=[
                    request().candidate,
                    request("tmp_*", match="glob").candidate.model_copy(
                        update={"name": "Other temporary filter"}
                    ),
                ]
            )
        ),
    )
    first = saved.settings.scope_rules[0]
    before = db.get_one(FilterGroupPolicy, saved.id).settings.copy()
    result = preview_filter(
        db,
        team,
        source.id,
        group_id,
        request(
            "kept_*", match="glob", existing_filter_id=first.id, policy_id=saved.id
        ),
    )
    assert result.excluded.count == 71 and result.included.count == 0
    overlapping = preview_filter(db, team, source.id, group_id, request())
    assert overlapping.excluded.count == 40 and overlapping.included.count == 31
    assert db.get_one(FilterGroupPolicy, saved.id).settings == before
    disabled = request("*", match="glob", policy_id=saved.id)
    disabled.candidate.enabled = False
    assert preview_filter(db, team, source.id, group_id, disabled).excluded.count == 40
    with pytest.raises(HTTPException) as stale:
        preview_filter(
            db,
            team,
            source.id,
            group_id,
            request(existing_filter_id="10000000-0000-4000-8000-000000000001"),
        )
    assert stale.value.status_code == 409


def test_catalog_schema_incomplete_and_permission_states(inventory):
    db, _, _, source, _, team, outsider, _, group_id, root = inventory
    assert (
        preview_filter(
            db,
            team,
            source.id,
            group_id,
            request("finance", kind="catalog", match="exact"),
        ).excluded.count
        == 1
    )
    result = preview_filter(
        db, team, source.id, group_id, request("test_*", kind="schema", match="glob")
    )
    assert result.excluded.count == 1 and result.included.count == 1
    assert result.excluded.items[0].name == "test_hidden"
    root.enumeration_complete = False
    db.commit()
    incomplete = preview_filter(
        db, team, source.id, group_id, request("nothing", match="exact")
    )
    assert (
        not incomplete.complete
        and incomplete.excluded.count is None
        and incomplete.included.known_count == 71
    )
    with pytest.raises(HTTPException) as denied:
        preview_filter(db, outsider, source.id, group_id, request())
    assert denied.value.status_code == 404
    with pytest.raises(ValidationError):
        request("(a+)+")
    # Case-preserving matching and full-name regex semantics never turn a prefix into an implicit wildcard.
    assert (
        preview_filter(
            db, team, source.id, group_id, request("^tmp_")
        ).excluded.known_count
        == 0
    )


def test_preview_http_contract_and_invalid_request_leave_draft_unchanged(
    inventory, monkeypatch
):
    # The new POST is a read computation, including on expression, ownership and stale-ID errors.
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.main import app

    db, _, _, source, _, team, outsider, _, group_id, _ = inventory
    before = db.scalar(select(func.count()).select_from(FilterGroupPolicy))
    # Authentication and database overrides must be undone even when an assertion fails.
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: team)
    path = f"/source-systems/{source.id}/filter-groups/{group_id}/filter-preview"
    with TestClient(app) as client:
        good = client.post(path, json=request().model_dump(mode="json"))
        assert good.status_code == 200 and good.json()["excluded"]["count"] == 40
        invalid = request().model_dump(mode="json")
        invalid["candidate"]["pattern"] = "(a+)+"
        assert client.post(path, json=invalid).status_code == 422
        assert (
            client.post(
                path,
                json=request(
                    existing_filter_id="10000000-0000-4000-8000-000000000001"
                ).model_dump(mode="json"),
            ).status_code
            == 409
        )
        app.dependency_overrides[get_current_user] = lambda: outsider
        assert (
            client.post(path, json=request().model_dump(mode="json")).status_code == 404
        )
    assert db.scalar(select(func.count()).select_from(FilterGroupPolicy)) == before


def test_table_draft_publication_and_removal_preserve_asset_assignment(inventory):
    # Previewing does not apply a filter; ordinary draft publication reconciles existing table eligibility.
    from tests.source_systems.test_filter_groups_mysql import catalog_asset

    db, _, _, source, domains, team, _, _, group_id, _ = inventory
    asset = catalog_asset(inventory)
    assert asset.external_qualified_name is not None
    asset.external_qualified_name = (
        asset.external_qualified_name.rsplit("/", 1)[0] + "/tmp_00"
    )
    db.commit()
    row = service.save_policy(
        db,
        team,
        source.id,
        group_id,
        GroupDraftInput(
            settings=FilterGroupPolicyInput(scope_rules=[request().candidate])
        ),
    )
    review = service.preview(db, team, source.id, group_id, row.id)
    service.publish(db, team, source.id, group_id, row.id, review.token)
    db.refresh(asset)
    assert not asset.scan_eligible and asset.effective_data_domain_id == domains[0].id
    empty = service.save_policy(
        db,
        team,
        source.id,
        group_id,
        GroupDraftInput(settings=FilterGroupPolicyInput()),
    )
    review = service.preview(db, team, source.id, group_id, empty.id)
    service.publish(db, team, source.id, group_id, empty.id, review.token)
    db.refresh(asset)
    assert asset.scan_eligible and asset.effective_data_domain_id == domains[0].id


def test_inventory_budget_is_explicit_and_parent_constraints_are_enforced(
    inventory, monkeypatch
):
    # Bounded work never presents a partial inventory total as exact or previews another group's parent.
    from app.source_systems import filter_group_preview

    db, _, _, source, _, team, _, _, group_id, root = inventory
    constrained = request()
    constrained.candidate.parent_identity = root.canonical_identity + "/production"
    assert (
        preview_filter(db, team, source.id, group_id, constrained).excluded.count == 40
    )
    constrained.candidate.parent_identity = root.canonical_identity
    with pytest.raises(HTTPException) as invalid:
        preview_filter(db, team, source.id, group_id, constrained)
    assert invalid.value.status_code == 422
    constrained.candidate.parent_identity = (
        root.canonical_identity.replace("finance", "outside") + "/production"
    )
    with pytest.raises(HTTPException) as outside:
        preview_filter(db, team, source.id, group_id, constrained)
    assert outside.value.status_code == 403
    monkeypatch.setattr(filter_group_preview, "PREVIEW_INVENTORY_LIMIT", 2)
    partial = preview_filter(db, team, source.id, group_id, request())
    assert (
        not partial.complete
        and partial.excluded.count is None
        and partial.included.count is None
    )


def test_candidate_addition_rejects_a_full_draft_without_saving(inventory):
    # A full draft produces a deliberate validation response instead of an internal model error.
    db, _, _, source, _, team, _, _, group_id, _ = inventory
    saved = service.save_policy(
        db,
        team,
        source.id,
        group_id,
        GroupDraftInput(settings=FilterGroupPolicyInput()),
    )
    row = db.get_one(FilterGroupPolicy, saved.id)
    row.settings = FilterGroupPolicyInput(
        scope_rules=[
            request(f"table_{index}", match="exact").candidate for index in range(500)
        ]
    ).model_dump(mode="json")
    db.commit()
    with pytest.raises(HTTPException) as full:
        preview_filter(db, team, source.id, group_id, request(policy_id=saved.id))
    assert full.value.status_code == 422 and "500 filters" in full.value.detail
    assert not db.dirty


@pytest.mark.parametrize("delegation", ["banking_*"], indirect=True)
def test_catalog_expressions_must_intersect_inherited_scope(delegation):
    # Impossible filters fail before preview or draft writes, including future-name glob checks.
    db, _, _, source, _, team, _, _, group_id, _ = delegation
    group = db.get_one(service.FilterGroup, group_id)
    before = db.scalar(select(func.count()).select_from(FilterGroupPolicy))
    outside: tuple[tuple[Literal["exact", "glob", "regex"], str], ...] = (
        ("exact", "banking2_test@"),
        ("glob", "banking2_*"),
        ("regex", "^banking2_.*"),
        ("exact", "Banking_test"),
    )
    for match, pattern in outside:
        candidate = GroupFilterInput(
            name="Outside scope", kind="catalog", match=match, pattern=pattern
        )
        for operation in (
            lambda candidate=candidate: preview_filter(
                db, team, source.id, group_id, FilterPreviewInput(candidate=candidate)
            ),
            lambda candidate=candidate: service.save_policy(
                db,
                team,
                source.id,
                group_id,
                GroupDraftInput(
                    settings=FilterGroupPolicyInput(scope_rules=[candidate])
                ),
            ),
        ):
            with pytest.raises(HTTPException) as error:
                operation()
            assert error.value.status_code == 422
            assert "banking_*" in error.value.detail
            assert pattern in error.value.detail
        assert db.scalar(select(func.count()).select_from(FilterGroupPolicy)) == before
    # Empty inventory is not proof of an invalid expression: future names and broad filters are valid.
    inside: tuple[tuple[Literal["exact", "glob", "regex"], str], ...] = (
        ("exact", "banking_future@"),
        ("glob", "banking_test*"),
        ("glob", "*test*"),
        ("regex", "^banking_.*"),
        ("regex", "^banking_[a-z]+$"),
    )
    for match, pattern in inside:
        service.validate_settings(
            db,
            source,
            group,
            FilterGroupPolicyInput(
                scope_rules=[
                    GroupFilterInput(
                        name="Within scope",
                        kind="catalog",
                        match=match,
                        pattern=pattern,
                    )
                ]
            ),
        )
    # Child names are bounded by their catalog at evaluation time, not by a catalog-name prefix.
    for kind in ("schema", "table"):
        service.validate_settings(
            db,
            source,
            group,
            FilterGroupPolicyInput(
                scope_rules=[
                    GroupFilterInput(
                        name="Child names", kind=kind, match="glob", pattern="tmp_*"
                    )
                ]
            ),
        )
