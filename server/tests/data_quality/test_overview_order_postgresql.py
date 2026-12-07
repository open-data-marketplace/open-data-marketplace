"""Default catalogue ordering uses existing eligibility evidence without changing live quality semantics."""

from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.data_quality.service import list_overview
from tests.assets.test_inventory_postgresql import inventory as inventory


def test_default_name_order_and_exact_payload_preserved(inventory):
    # The browser must retain exact IDs, stored fields and summary counts while avoiding a nullable-name sort.
    statements = []

    def collect(_db, _cursor, statement, _parameters, _context, _many):
        # Inspect query shapes only; caller and provider values stay out of evidence.
        statements.append(statement)

    with Session(inventory) as db:
        expected = db.execute(
            text(
                "SELECT id,name,metadata_json FROM asset WHERE scan_eligible IS TRUE ORDER BY name,id LIMIT 25"
            )
        ).all()
        event.listen(inventory, "before_cursor_execute", collect)
        try:
            result = list_overview(db, search_check_names=False)
        finally:
            event.remove(inventory, "before_cursor_execute", collect)
    assert result.total == result.summary.total_assets == 4900
    assert [item.asset.id for item in result.items] == [row.id for row in expected]
    assert [item.asset_record.metadata_json for item in result.items] == [
        row.metadata_json for row in expected
    ]
    page = statements[-1]
    ordering = page.rsplit("ORDER BY", 1)[1]
    assert "asset.name ASC" in ordering and "CASE" not in ordering
    assert "asset.scan_eligible IS true" in page
    assert "domain AS domain_1" not in page


def test_empty_exact_search_does_not_run_ordered_page(inventory):
    # Only a successful exact zero can omit the page; no timeout/error is converted to an empty response.
    statements = []

    def collect(_db, _cursor, statement, _parameters, _context, _many):
        # Count all service statements so a hidden full ordered traversal cannot return unnoticed.
        statements.append(statement)

    event.listen(inventory, "before_cursor_execute", collect)
    try:
        with Session(inventory) as db:
            result = list_overview(
                db, search="never_present_zqx_20261118", search_check_names=False
            )
    finally:
        event.remove(inventory, "before_cursor_execute", collect)
    assert result.total == result.summary.total_assets == 0 and result.items == []
    assert len(statements) == 1


def test_empty_quality_filter_keeps_unfiltered_distribution(inventory):
    # A quality-only filter may empty the page without erasing the surrounding Asset-scope summary.
    with Session(inventory) as db:
        assert db.scalar(text("SELECT count(*)FROM data_quality_check")) == 0
        result = list_overview(db, monitored_only=True, search_check_names=False)
    assert result.total == 0 and result.items == []
    assert result.summary.total_assets == result.summary.unknown_assets == 4900


def test_nullable_quality_sort_retains_null_handling(inventory):
    # The name-only optimization must not remove null ordering from score/coverage and other optional quality values.
    statements = []

    def collect(_db, _cursor, statement, _parameters, _context, _many):
        # Retain only SQL text; quality values and permissions are checked through the returned contract.
        statements.append(statement)

    event.listen(inventory, "before_cursor_execute", collect)
    try:
        with Session(inventory) as db:
            result = list_overview(db, sort_by="score", search_check_names=False)
    finally:
        event.remove(inventory, "before_cursor_execute", collect)
    assert result.total == 4900
    assert [item.asset.id for item in result.items] == list(range(1, 26))
    assert "CASE" in statements[-1].rsplit("ORDER BY", 1)[1]
