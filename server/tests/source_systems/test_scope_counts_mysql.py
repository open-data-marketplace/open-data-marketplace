"""Policy-bound live counts use isolated PostgreSQL and controlled provider failures; never import Assets."""

from unittest.mock import patch

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, update

from app.assets.model import Asset
from app.connectors.errors import ConnectorConnectionError
from app.source_systems.model import SourceSystemConnection, SourceSystemSyncRun
from app.source_systems.scan_model import (
    DiscoveredContainer,
    ScanDomainRule,
    ScanPolicy,
)
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput, ScopeRuleInput
from app.source_systems.scan_service import preview
from app.source_systems.scope_counts import scope_counts
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.users.model import User
from tests.source_systems.test_scan_policy_mysql import apply, draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.fixture(autouse=True)
def controlled_inventory_authority(world, monkeypatch):
    # Only this fully mocked anonymous loopback endpoint certifies unfiltered preview counts.
    connection = world[0].scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == world[3].id
        )
    )
    monkeypatch.setenv(
        "UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT", str(connection.port)
    )


def setup(world, *, published=True):
    # A names-only Unity connection deliberately has no imported metadata to count from.
    db, _, _, source, domains = world
    source.source_type = "unity_catalog"
    source.data_domain_id = None
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    assert connection is not None
    connection.connector_type = "unity_catalog"
    connection.connection_options_json = {"protocol": "http", "authentication": "none"}
    db.commit()
    from uuid import uuid4

    from app.source_systems import filter_group_service
    from app.source_systems.filter_group_schemas import GroupInput, GroupSaveInput
    from app.source_systems.scan_schemas import FilterGroupPolicyInput, GroupFilterInput

    keys = {name: str(uuid4()) for name in ("main", "empty", "blocked")}
    settings = PolicyInput(
        catalog_review_enabled=True,
        default_scan_action="exclude",
        unmatched_domain_action="unassigned",
        scope_rules=[
            ScopeRuleInput(
                name=name,
                kind="catalog",
                match="exact",
                pattern=name,
                action="exclude" if name == "blocked" else "include",
                logical_key=keys[name],
            )
            for name in keys
        ],
        domain_rules=[
            DomainRuleInput(
                name=name,
                kind="catalog",
                match="exact",
                pattern=name,
                action="domain",
                logical_key=keys[name],
                domain_id=domains[0 if name == "main" else 1].id,
            )
            for name in ("main", "empty")
        ],
    )
    if published:
        apply(world, draft(world, settings))
        from tests.source_systems.test_filter_groups_mysql import discover_catalog

        discover_catalog(db, source, "main")
        # Teams narrow schema scope through Filter Groups; catalog ownership remains inherited.
        group = filter_group_service.manage_group(
            db,
            world[2],
            source.id,
            GroupInput(
                name="Preview schema filters",
                domain_id=domains[0].id,
            ),
        )
        filter_group_service.save_filters(
            db,
            world[2],
            source.id,
            group.id,
            GroupSaveInput(
                group_revision=group.revision,
                active_policy_id=group.active_policy_id,
                settings=FilterGroupPolicyInput(
                    scope_rules=[
                        GroupFilterInput(
                            name="Staging exclusion",
                            kind="schema",
                            match="exact",
                            pattern="staging",
                            action="exclude",
                        )
                    ]
                ),
            ),
        )
    policy = draft(world, settings)
    stored_policy = db.get_one(ScanPolicy, policy.id)
    return stored_policy, preview(db, source, stored_policy).token


def provider_rows():
    # Only native listing payloads are needed: no table detail, column request or SQL definition.
    return [
        {"name": "table_one", "table_type": "MANAGED"},
        {"name": "view_one", "table_type": "VIEW"},
    ]


def test_draft_counts_never_traverse_unpublished_catalog_admission(world):
    db, _, actor, source, _ = world
    policy, token = setup(world, published=False)
    before = counts_snapshot(db)
    with (
        patch.object(
            UnityCatalogRestClient,
            "list_catalogs",
            return_value=iter([{"name": "main"}]),
        ),
        patch.object(UnityCatalogRestClient, "list_schemas") as schemas,
        patch.object(UnityCatalogRestClient, "list_tables") as tables,
        patch.object(UnityCatalogRestClient, "get_table") as detail,
    ):
        result = scope_counts(db, actor, source.id, policy.id, token)
    assert result.status == "partial"
    assert result.diagnostics == ["unpublished_catalog_scope"]
    assert sum(row.catalogs for row in result.domains) == 1
    assert sum(row.schemas + row.tables + row.views for row in result.domains) == 0
    schemas.assert_not_called()
    tables.assert_not_called()
    detail.assert_not_called()
    assert counts_snapshot(db) == before


def counts_snapshot(db):
    # A read-only preview cannot create inventory, jobs, Assets or policy versions.
    return tuple(
        db.scalar(select(func.count()).select_from(model))
        for model in (Asset, DiscoveredContainer, SourceSystemSyncRun, ScanPolicy)
    )


def test_live_counts_include_schema_overrides_empty_catalogs_and_exclusion_precedence(
    world,
):
    db, _, actor, source, domains = world
    policy, token = setup(world)
    before = counts_snapshot(db)
    with (
        patch.object(
            UnityCatalogRestClient,
            "list_catalogs",
            return_value=iter(
                [{"name": "main"}, {"name": "empty"}, {"name": "blocked"}]
            ),
        ) as catalogs,
        patch.object(
            UnityCatalogRestClient,
            "list_schemas",
            side_effect=lambda catalog, **_: iter(
                [{"name": name} for name in ["core", "private", "staging"]]
                if catalog == "main"
                else []
            ),
        ) as schemas,
        patch.object(
            UnityCatalogRestClient,
            "list_tables",
            side_effect=lambda catalog, schema, **_: iter(
                provider_rows()
                if schema == "core"
                else [{"name": "private_view", "table_type": "VIEW"}]
            ),
        ) as tables,
        patch.object(UnityCatalogRestClient, "get_table") as detail,
    ):
        result = scope_counts(db, actor, source.id, policy.id, token)
    assert result.status == "complete"
    rows = {row.domain_id: row for row in result.domains}
    assert (
        rows[domains[0].id].catalogs,
        rows[domains[0].id].schemas,
        rows[domains[0].id].tables,
        rows[domains[0].id].views,
    ) == (1, 2, 1, 2)
    assert (
        rows[domains[1].id].catalogs,
        rows[domains[1].id].schemas,
        rows[domains[1].id].tables,
        rows[domains[1].id].views,
    ) == (1, 0, 0, 0)
    assert [call.args[0] for call in schemas.call_args_list] == ["main", "empty"]
    assert [call.args[1] for call in tables.call_args_list] == ["core", "private"]
    assert all(
        call.kwargs["include_columns"] is False for call in tables.call_args_list
    )
    catalogs.assert_called_once()
    detail.assert_not_called()
    assert counts_snapshot(db) == before
    assert preview(db, source, policy).token == token


def test_partial_listing_never_claims_exact_zero(world):
    db, _, actor, source, _ = world
    policy, token = setup(world)

    def incomplete(*_, **__):
        # A later-page error retains observed lower bounds and cannot affect existing inventory or lifecycle.
        yield {"name": "observed", "table_type": "MANAGED"}
        raise ConnectorConnectionError()

    with (
        patch.object(
            UnityCatalogRestClient,
            "list_catalogs",
            return_value=iter([{"name": "main"}]),
        ),
        patch.object(
            UnityCatalogRestClient,
            "list_schemas",
            return_value=iter([{"name": "core"}]),
        ),
        patch.object(UnityCatalogRestClient, "list_tables", side_effect=incomplete),
    ):
        result = scope_counts(db, actor, source.id, policy.id, token)
    assert result.status == "partial"
    assert result.domains[0].tables == 1
    assert "source_unavailable" in result.diagnostics


def test_stale_and_unauthorized_requests_do_not_contact_source(world):
    db, _, actor, source, _ = world
    policy, _ = setup(world)
    with patch.object(UnityCatalogRestClient, "list_catalogs") as catalogs:
        with pytest.raises(HTTPException) as stale:
            scope_counts(db, actor, source.id, policy.id, "obsolete")
        assert stale.value.status_code == 409
        visitor = User(
            username="scope_counts_visitor", email="", password="unused", role="guest"
        )
        db.add(visitor)
        db.commit()
        with pytest.raises(HTTPException) as denied:
            scope_counts(db, visitor, source.id, policy.id, "obsolete")
        assert denied.value.status_code == 403
        with pytest.raises(HTTPException) as missing:
            scope_counts(db, actor, source.id, policy.id + 1000000, "obsolete")
        assert missing.value.status_code == 404
        catalogs.assert_not_called()


def test_concurrent_policy_changes_discard_obsolete_counts(world):
    db, factory, actor, source, _ = world
    policy, token = setup(world)

    def change(**_):
        # Publication/revocation races must not make an old overview appear current.
        with factory() as other, other.begin():
            other.execute(
                update(ScanPolicy)
                .where(ScanPolicy.id == policy.id)
                .values(revision=policy.revision + 1)
            )
        yield {"name": "empty"}

    with (
        patch.object(UnityCatalogRestClient, "list_catalogs", side_effect=change),
        patch.object(UnityCatalogRestClient, "list_schemas", return_value=iter([])),
        pytest.raises(HTTPException) as stale,
    ):
        scope_counts(db, actor, source.id, policy.id, token)
    assert stale.value.status_code == 409


def test_unresolved_catalogs_are_not_traversed_for_review_counts(world):
    # Catalog-only configuration stays fast: overview reads only scopes that could actually be scanned.
    db, _, actor, source, _ = world
    policy, _ = setup(world)
    rule = db.scalar(
        select(ScanDomainRule).where(
            ScanDomainRule.policy_id == policy.id, ScanDomainRule.kind == "catalog"
        )
    )
    assert rule is not None
    rule.pattern = "main"
    db.commit()
    token = preview(db, source, policy).token
    with (
        patch.object(
            UnityCatalogRestClient,
            "list_catalogs",
            return_value=iter([{"name": "main"}, {"name": "pending"}]),
        ),
        patch.object(
            UnityCatalogRestClient,
            "list_schemas",
            side_effect=lambda *_args, **_kwargs: iter([]),
        ) as schemas,
    ):
        result = scope_counts(db, actor, source.id, policy.id, token)
    assert result.status == "complete"
    assert result.domains[0].catalogs == 1
    assert [call.args[0] for call in schemas.call_args_list] == ["main"]


def test_revoked_session_cannot_receive_inflight_counts(world):
    # A connection read started before logout or account revocation must not disclose a late overview.
    db, factory, actor, source, _ = world
    policy, token = setup(world)
    actor_id = actor.id

    def revoke(**_):
        with factory() as other, other.begin():
            other.execute(
                update(User)
                .where(User.id == actor_id)
                .values(session_version=User.session_version + 1)
            )
        yield {"name": "empty"}

    with (
        patch.object(UnityCatalogRestClient, "list_catalogs", side_effect=revoke),
        patch.object(UnityCatalogRestClient, "list_schemas", return_value=iter([])),
        pytest.raises(HTTPException) as revoked,
    ):
        scope_counts(db, actor, source.id, policy.id, token)
    assert revoked.value.status_code == 403
