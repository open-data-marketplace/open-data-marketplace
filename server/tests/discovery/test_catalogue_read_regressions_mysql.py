"""Keep eligibility filtering and Domain quality reads valid on supported MySQL."""

from sqlalchemy import select, text
from sqlalchemy.orm import aliased

from app.assets.lineage_service import read_lineage
from app.assets.model import Asset
from app.classifications.discovery import statistics
from app.data_quality.hierarchy import read_asset_aggregate
from app.data_quality.service import read_domain_quality_overview
from app.source_systems.browser_service import list_source_assets
from app.source_systems.model import SourceSystem
from app.source_systems.scan_schemas import PolicyInput, ScopeRuleInput
from tests.source_systems.test_scan_policy_mysql import apply, draft, scan
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def test_joined_asset_aliases_retain_eligibility_and_explicit_inventory_access(world):
    # Source browsing must adapt the eligibility boundary to the joined Asset alias.
    assert scan(world).status == "succeeded"
    db, _factory, _admin, source, _domains = world
    asset = aliased(Asset)
    statement = (
        select(asset.id)
        .select_from(SourceSystem)
        .join(asset, asset.source_system_id == SourceSystem.id)
        .where(SourceSystem.id == source.id)
    )
    original = set(db.scalars(statement))
    assert len(original) == 2

    # A published exclusion hides catalogue rows while the trusted inventory retains their identities.
    policy = draft(
        world,
        PolicyInput(
            scope_rules=[
                ScopeRuleInput(
                    name="Hold finance",
                    kind="database",
                    pattern="finance",
                    action="exclude",
                )
            ]
        ),
    )
    apply(world, policy)
    assert list(db.scalars(statement)) == []
    assert (
        set(db.scalars(statement.execution_options(include_excluded_assets=True)))
        == original
    )


def test_asset_backed_classification_quality_lineage_and_source_reads(world):
    # These independent read models all pass through the same scan-eligibility boundary.
    assert scan(world).status == "succeeded"
    db, _factory, admin, source, _domains = world
    assets = list(db.scalars(select(Asset).where(Asset.source_system_id == source.id)))
    table = next(asset for asset in assets if asset.asset_type.code == "table")
    assert len(statistics(db, admin)) == 4
    assert read_asset_aggregate(db, table.id).asset_id == table.id
    assert (
        read_lineage(
            table.id, db, direction="both", depth=2, level="table"
        ).root_asset_id
        == table.id
    )
    assert list_source_assets(source.id, db).total == len(assets)


def test_domain_quality_groups_effective_domains_under_strict_mysql(world):
    # Explicit overrides, inherited ownership and unassigned Assets must keep their separate meanings.
    assert scan(world).status == "succeeded"
    db, _factory, _admin, source, domains = world
    assert int(db.scalar(text("SHOW server_version_num"))) >= 160000
    table = next(
        asset
        for asset in db.scalars(
            select(Asset).where(Asset.source_system_id == source.id)
        )
        if asset.asset_type.code == "table"
    )
    table.data_domain_id = domains[1].id
    db.add(Asset(name="Unassigned quality context", asset_type_id=table.asset_type_id))
    db.commit()
    page = read_domain_quality_overview(db)
    items = {item.domain_id: item for item in page.items}
    assert items[domains[0].id].total_assets == 1
    assert items[domains[1].id].total_assets == 1

    # Retained excluded inventory must not increase either Domain's visible quality totals.
    table.scan_eligible = False
    db.commit()
    items = {item.domain_id: item for item in read_domain_quality_overview(db).items}
    assert items[domains[0].id].total_assets == 1
    assert items[domains[1].id].total_assets == 0
