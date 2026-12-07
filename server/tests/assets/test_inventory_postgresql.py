"""Preserve bounded Asset inventory contracts on a realistic isolated physical catalogue."""

import pytest
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.assets.service import _inventory_search_memory, list_assets
from scripts.benchmark_assets import seed_population


@pytest.fixture(scope="module")
def inventory(committed_catalogue: Engine) -> Engine:
    # Existing test infrastructure owns this schema; no public/application data is seeded.
    with committed_catalogue.begin() as connection:
        seed_population(connection, 5000)
    return committed_catalogue


def test_deep_page_preserves_exact_total_payload_and_stable_ties(inventory):
    # Duplicate column names still page by name then ID; wide metadata belongs only to returned rows.
    with Session(inventory) as db:
        expected = list(
            db.scalars(
                select(Asset.id).order_by(Asset.name, Asset.id).offset(4000).limit(25)
            )
        )
        result = list_assets(
            db,
            asset_type_ids=None,
            statuses=None,
            source_system_ids=None,
            search="",
            offset=4000,
            limit=25,
        )
        assert result.total == 4900
        assert [row.id for row in result.items] == expected
        for row in result.items:
            stored = db.get(Asset, row.id)
            assert stored is not None
            assert row.metadata_json == stored.metadata_json
            assert row.created_at == stored.created_at
        assert all(identifier % 50 for identifier in expected)


@pytest.mark.parametrize(
    "search,expected",
    [
        ("capacity-needle-314159", [4999]),
        ("literal_100%/", [4997]),
        ("cafe_asset_marker", [4998]),
        ("never-present-zqxw", []),
    ],
)
def test_selective_escaped_and_collated_filters_retain_totals(
    inventory, search, expected
):
    # Literal SQL wildcards and accent/case folding retain the existing text-comparator semantics.
    with Session(inventory) as db:
        result = list_assets(
            db,
            asset_type_ids=None,
            statuses=None,
            source_system_ids=None,
            search=search,
            offset=0,
            limit=25,
        )
        assert result.total == len(expected)
        assert [row.id for row in result.items] == expected
        exhausted = list_assets(
            db,
            asset_type_ids=None,
            statuses=None,
            source_system_ids=None,
            search=search,
            offset=100,
            limit=25,
        )
        assert exhausted.total == len(expected) and exhausted.items == []


def test_source_status_and_origin_filters_remain_authoritative(inventory):
    # An empty filtered page is not a zero total, and archived/missing eligible records remain discoverable.
    with Session(inventory) as db:
        result = list_assets(
            db,
            asset_type_ids=None,
            statuses=["missing"],
            source_system_ids=None,
            search="",
            offset=0,
            limit=100,
        )
        assert result.total == 100 and all(
            item.status == "missing" for item in result.items
        )
        scoped = list_assets(
            db,
            asset_type_ids=None,
            statuses=None,
            source_system_ids=[1],
            origins=["manual"],
            search="",
            offset=0,
            limit=100,
        )
        expected = db.scalar(
            select(func.count(Asset.id)).where(
                Asset.source_system_id == 1, Asset.origin == "manual"
            )
        )
        assert scoped.total == expected
        assert all(
            item.source_system_id == 1 and item.origin == "manual"
            for item in scoped.items
        )


@pytest.mark.parametrize(
    "search,total,expected",
    [("id", 980, list(range(507, 700, 8))), ("zx", 0, []), ("%", 1, [4997])],
)
def test_short_patterns_preserve_matching_escaping_and_stable_pages(
    inventory, search, total, expected
):
    # Short searches remain supported without treating SQL wildcard characters as operators.
    with Session(inventory) as db:
        result = list_assets(
            db,
            asset_type_ids=None,
            statuses=None,
            source_system_ids=None,
            search=search,
            offset=0,
            limit=25,
        )
        assert result.total == total
        assert [item.id for item in result.items] == expected


def test_search_deduplicates_fields_without_broadening_scope(inventory):
    # One Asset matching several text fields counts once; exclusions apply to every UNION branch.
    with inventory.connect() as connection:
        transaction = connection.begin()
        connection.execute(
            update(Asset.__table__)
            .where(Asset.id.in_([1, 50]))
            .values(
                name="multi_marker",
                display_name="multi_marker",
                description="multi_marker",
                external_qualified_name="multi_marker",
            )
        )
        with Session(connection) as db:
            result = list_assets(
                db,
                asset_type_ids=None,
                statuses=None,
                source_system_ids=None,
                search="multi_marker",
                offset=0,
                limit=25,
            )
            assert result.total == 1 and [item.id for item in result.items] == [1]
            for statuses, source_ids in [(["missing"], None), (None, [2])]:
                excluded = list_assets(
                    db,
                    asset_type_ids=None,
                    statuses=statuses,
                    source_system_ids=source_ids,
                    search="multi_marker",
                    offset=0,
                    limit=25,
                )
                assert excluded.total == 0 and excluded.items == []
        transaction.rollback()


@pytest.mark.parametrize("memory", ["4MB", "32MB"])
def test_search_memory_is_scoped_and_failure_safe(inventory, memory):
    # The read may increase its own bitmap allowance, never lower policy or leak settings to a caller.
    with Session(inventory) as db:
        connection = db.connection()
        connection.execute(
            text("SELECT set_config('work_mem',:memory,true)"), {"memory": memory}
        )
        pending = Asset(
            name="Uncommitted caller work",
            asset_type_id=db.scalar(select(Asset.asset_type_id).limit(1)),
        )
        db.add(pending)
        with _inventory_search_memory(db):
            assert connection.scalar(text("SHOW work_mem")) == (
                "16MB" if memory == "4MB" else "32MB"
            )
            assert pending.id is None and pending in db.new
        assert connection.scalar(text("SHOW work_mem")) == memory
        with pytest.raises(DBAPIError):
            with _inventory_search_memory(db):
                connection.execute(text("SELECT 1/0"))
        assert connection.scalar(text("SHOW work_mem")) == memory
        assert connection.scalar(text("SHOW statement_timeout")) == "5s"
        assert pending.id is None and pending in db.new
