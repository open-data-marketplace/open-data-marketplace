"""Native metadata pages must respect the configured row budget without certifying truncated populations."""

import re
from typing import cast

import pytest

from app.connectors.errors import ConnectorDiscoveryError
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.sql_warehouse.metadata import NativeMetadataReader


def inventory(monkeypatch, *, columns=0, tables=1, maximum=501):
    # A deterministic warehouse honors each requested LIMIT, so the test observes actual overfetch rather than mock artifacts.
    instance = object.__new__(NativeMetadataReader)
    instance.options = UnityCatalogConnectionOptions(sql_maximum_rows=maximum)
    calls = []

    def query(statement, parameters):
        # Distinguish structural pages from their typed columns without contacting a real provider.
        match = re.search(r"LIMIT (\d+) OFFSET (\d+)", statement)
        assert match is not None
        limit, offset = map(int, match.groups())
        kind = "columns" if ".columns " in statement else "tables"
        rows = (
            [
                {
                    "table_name": "table_0",
                    "column_name": f"column_{number}",
                    "ordinal_position": str(number + 1),
                    "data_type": "BIGINT",
                    "is_nullable": "NO",
                }
                for number in range(columns)
            ]
            if kind == "columns"
            else [
                {"table_name": f"table_{number}", "table_type": "MANAGED"}
                for number in range(tables)
            ]
        )
        page = rows[offset : offset + limit]
        calls.append((kind, limit, offset, len(page)))
        return page

    monkeypatch.setattr(instance, "query", query)
    monkeypatch.setattr(
        instance,
        "_identity_batch",
        lambda operation, catalog, schema, names, **kwargs: {
            name: {"table_id": "opaque-" + name} for name in names
        },
    )
    return instance, calls


@pytest.mark.parametrize("columns", [501, 550])
def test_column_limit_never_returns_a_capped_population_as_complete(
    monkeypatch, columns
):
    # Reaching the configured boundary cannot prove the rest of the table's columns are absent.
    instance, calls = inventory(monkeypatch, columns=columns)
    with pytest.raises(ConnectorDiscoveryError):
        instance.read_page("tables", catalog="catalog", schema="schema")
    assert [row[1] for row in calls if row[0] == "columns"] == [500, 1]
    assert sum(row[3] for row in calls if row[0] == "columns") == 501


def test_exhausted_columns_below_non_round_limit_keep_exact_types(monkeypatch):
    # An empty bounded final page proves exhaustion and preserves all typed column facts.
    instance, calls = inventory(monkeypatch, columns=500)
    rows, token = instance.read_page("tables", catalog="catalog", schema="schema")
    assert token is None
    columns = cast(list[dict[str, object]], rows[0]["columns"])
    assert len(columns) == 500
    assert columns[0] == {
        "name": "column_0",
        "type_text": "BIGINT",
        "type_name": "BIGINT",
        "nullable": False,
        "position": 0,
        "comment": None,
    }
    assert [row[1] for row in calls if row[0] == "columns"] == [500, 1]


def test_namespace_last_page_does_not_overrun_the_row_limit(monkeypatch):
    # Preserve bounded progress, then fail conservatively instead of importing rows beyond the namespace budget.
    instance, calls = inventory(monkeypatch, tables=530)
    token = None
    observed = []
    with pytest.raises(ConnectorDiscoveryError):
        while True:
            rows, token = instance.read_page(
                "tables",
                catalog="catalog",
                schema="schema",
                token=token,
                include_columns=False,
            )
            observed.extend(row["name"] for row in rows)
            if token is None:
                pytest.fail("A full row budget cannot certify namespace completeness")
    assert len(observed) == len(set(observed)) == 501
    assert calls[-1] == ("tables", 1, 500, 1)


def test_default_limit_retains_existing_query_shape_and_metadata(monkeypatch):
    # Existing 1x baselines use the default limit; this boundary repair must not change their normal extraction work.
    instance, calls = inventory(monkeypatch, columns=8, maximum=50000)
    rows, token = instance.read_page("tables", catalog="catalog", schema="schema")
    assert token is None
    assert len(cast(list[dict[str, object]], rows[0]["columns"])) == 8
    assert calls == [("tables", 50, 0, 1), ("columns", 500, 0, 8)]


def test_oversized_namespace_response_cannot_certify_completeness(monkeypatch):
    # A provider/proxy that ignores SQL LIMIT must fail before identity lookup or metadata application.
    instance, _ = inventory(monkeypatch)
    monkeypatch.setattr(
        instance,
        "query",
        lambda *_: [
            {"table_name": f"table_{number}", "table_type": "MANAGED"}
            for number in range(51)
        ],
    )
    with pytest.raises(ConnectorDiscoveryError):
        instance.read_page(
            "tables", catalog="catalog", schema="schema", include_columns=False
        )
