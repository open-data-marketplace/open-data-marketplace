"""Native SQL metadata keeps exact provider identities while avoiding per-object REST requests."""

import pytest
from pydantic import SecretStr

from app.connectors.errors import ConnectorDiscoveryError, ConnectorPermissionError
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.sql_warehouse.metadata import NativeMetadataReader


def reader(monkeypatch, responses):
    # Synthetic transports prove identity joins without provider credentials or metadata writes.
    instance = NativeMetadataReader(
        "example.cloud.databricks.com",
        443,
        SecretStr("synthetic"),
        UnityCatalogConnectionOptions(),
        None,
    )
    calls = []

    def get(path, query):
        # Preserve query snapshots because subsequent cursor pages may update the request dictionary.
        calls.append((path, dict(query)))
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(instance, "_get", get)
    return instance, calls


def test_positive_identity_pages_are_reused_without_rest_metadata(monkeypatch):
    # One listing replaces per-table identity requests; comments and REST-only names cannot enter SQL results.
    instance, calls = reader(
        monkeypatch,
        [
            {
                "tables": [
                    {
                        "name": "one",
                        "table_id": "id1",
                        "metastore_id": "meta",
                        "comment": "private REST",
                    },
                    {"name": "two", "table_id": "id2", "metastore_id": "meta"},
                    {"name": "REST-only", "table_id": "extra"},
                ]
            }
        ],
    )
    assert instance._identity_batch("tables", "cat", "schema", {"one"}) == {
        "one": {"table_id": "id1", "metastore_id": "meta"}
    }
    assert instance._identity_batch("tables", "cat", "schema", {"two"}) == {
        "two": {"table_id": "id2", "metastore_id": "meta"}
    }
    assert len(calls) == 1
    assert calls[0][1] == {
        "max_results": 100,
        "catalog_name": "cat",
        "schema_name": "schema",
        "omit_columns": True,
    }
    instance.close()


def test_case_sensitive_identity_join_and_pagination(monkeypatch):
    # Provider names with different casing are independent identities, including across pages.
    instance, calls = reader(
        monkeypatch,
        [
            {
                "catalogs": [{"name": "Case", "catalog_id": "upper"}],
                "next_page_token": "next",
            },
            {"catalogs": [{"name": "case", "catalog_id": "lower"}]},
        ],
    )
    assert instance._identity_batch("catalogs", None, None, {"case"}) == {
        "case": {"catalog_id": "lower"}
    }
    assert calls[1][1]["page_token"] == "next"
    instance.close()


@pytest.mark.parametrize(
    "bad",
    [
        ConnectorPermissionError(),
        ConnectorDiscoveryError(),
        {"tables": None},
        {"tables": [{"name": "one", "table_id": "id"}], "next_page_token": 42},
    ],
)
def test_unavailable_identity_listing_keeps_exact_get_fallback(monkeypatch, bad):
    # A restricted listing must not turn SQL-visible metadata into absent or differently identified assets.
    instance, calls = reader(monkeypatch, [bad, {"table_id": "exact"}])
    monkeypatch.setattr(
        instance,
        "query",
        lambda *_: [{"table_name": "one", "table_type": "MANAGED", "comment": "SQL"}],
    )
    rows, _ = instance.read_page(
        "tables", catalog="cat", schema="schema", include_columns=False
    )
    assert rows[0]["table_id"] == "exact" and rows[0]["comment"] == "SQL"
    assert calls[-1][0].endswith("/tables/cat.schema.one")
    instance.close()


def test_missing_sql_name_falls_back_without_adopting_other_rest_rows(monkeypatch):
    # A filtered listing can omit an otherwise accessible exact table identity.
    instance, calls = reader(
        monkeypatch,
        [
            {"tables": [{"name": "other", "table_id": "extra"}]},
            {"table_id": "exact", "comment": "REST"},
        ],
    )
    monkeypatch.setattr(
        instance,
        "query",
        lambda *_: [{"table_name": "one", "table_type": "MANAGED", "comment": "SQL"}],
    )
    rows, _ = instance.read_page(
        "tables", catalog="cat", schema="schema", include_columns=False
    )
    assert (
        len(rows) == 1
        and rows[0]["table_id"] == "exact"
        and rows[0]["comment"] == "SQL"
    )
    assert len(calls) == 2
    instance.close()


def test_repeated_cursor_is_bounded_and_falls_back(monkeypatch):
    # Broken provider pagination cannot consume an unbounded request budget.
    instance, calls = reader(
        monkeypatch,
        [
            {"schemas": [], "next_page_token": "again"},
            {"schemas": [], "next_page_token": "again"},
        ],
    )
    assert instance._identity_batch("schemas", "cat", None, {"missing"}) == {}
    assert len(calls) == 2
    instance.close()


def test_conflicting_provider_ids_are_rejected(monkeypatch):
    # Ambiguous provider identities must fail rather than choosing an arbitrary asset identity.
    instance, _ = reader(
        monkeypatch,
        [
            {
                "catalogs": [
                    {"name": "one", "catalog_id": "id1"},
                    {"name": "one", "catalog_id": "id2"},
                ]
            }
        ],
    )
    with pytest.raises(ConnectorDiscoveryError):
        instance._identity_batch("catalogs", None, None, {"one"})
    instance.close()


def test_listing_without_object_id_keeps_detail_identity(monkeypatch):
    # A parent/metastore ID is not the table identity and must not create name-only replacements.
    instance, calls = reader(
        monkeypatch,
        [
            {"tables": [{"name": "one", "metastore_id": "parent"}]},
            {"table_id": "exact", "metastore_id": "parent"},
        ],
    )
    monkeypatch.setattr(
        instance, "query", lambda *_: [{"table_name": "one", "table_type": "MANAGED"}]
    )
    rows, _ = instance.read_page(
        "tables", catalog="cat", schema="schema", include_columns=False
    )
    assert rows[0]["table_id"] == "exact" and rows[0]["metastore_id"] == "parent"
    assert len(calls) == 2
    instance.close()


def test_table_listing_without_metastore_preserves_detail_fence(monkeypatch):
    # Compact provider responses must not discard the metastore boundary retained by prior imports.
    instance, calls = reader(
        monkeypatch,
        [
            {"tables": [{"name": "one", "table_id": "exact"}]},
            {"table_id": "exact", "metastore_id": "meta"},
        ],
    )
    monkeypatch.setattr(
        instance, "query", lambda *_: [{"table_name": "one", "table_type": "MANAGED"}]
    )
    rows, _ = instance.read_page(
        "tables", catalog="cat", schema="schema", include_columns=False
    )
    assert rows[0]["metastore_id"] == "meta" and len(calls) == 2
    instance.close()


def test_oversized_listing_is_bounded_and_missing_name_uses_detail(monkeypatch):
    # Identity acceleration is bounded even when a provider ignores its requested page size.
    instance, calls = reader(
        monkeypatch,
        [
            {"catalogs": [{"name": str(i), "catalog_id": str(i)} for i in range(501)]},
            {"catalog_id": "last"},
        ],
    )
    instance.options = UnityCatalogConnectionOptions(sql_maximum_rows=500)
    monkeypatch.setattr(instance, "query", lambda *_: [{"catalog_name": "500"}])
    rows, _ = instance.read_page("catalogs")
    assert rows[0]["catalog_id"] == "last" and len(calls) == 2
    assert len(instance._identity_indexes[("catalogs", None, None)].rows) == 500
    instance.close()


def test_empty_advancing_identity_pages_have_a_request_bound(monkeypatch):
    # Empty pages with ever-changing cursors cannot hold a metadata page indefinitely.
    instance, calls = reader(
        monkeypatch, [{"catalogs": [], "next_page_token": str(i)} for i in range(5)]
    )
    instance.options = UnityCatalogConnectionOptions(sql_maximum_rows=500)
    assert instance._identity_batch("catalogs", None, None, {"missing"}) == {}
    assert len(calls) == 5
    instance.close()


def test_restarted_enumeration_refreshes_positive_identity(monkeypatch):
    # Recreated provider objects need their new identity when the caller restarts enumeration.
    instance, calls = reader(
        monkeypatch,
        [
            {"catalogs": [{"name": "catalog", "catalog_id": "before"}]},
            {"catalogs": [{"name": "catalog", "catalog_id": "after"}]},
        ],
    )
    monkeypatch.setattr(instance, "query", lambda *_: [{"catalog_name": "catalog"}])
    try:
        assert instance.read_page("catalogs")[0][0]["catalog_id"] == "before"
        assert instance.read_page("catalogs")[0][0]["catalog_id"] == "after"
        assert len(calls) == 2
    finally:
        instance.close()


def test_prior_population_caches_are_released(monkeypatch):
    # A Source with many schemas must not retain an identity dictionary for every previously scanned schema.
    instance, _ = reader(
        monkeypatch,
        [
            {"tables": [{"name": "table", "table_id": "id", "metastore_id": "meta"}]}
            for _ in range(50)
        ],
    )
    try:
        for number in range(50):
            instance._identity_batch("tables", "catalog", str(number), {"table"})
            assert list(instance._identity_indexes) == [
                ("tables", "catalog", str(number))
            ]
    finally:
        instance.close()


@pytest.mark.parametrize("identity", ["x" * 701, {"unexpected": "object"}, 123])
def test_malformed_listing_identity_uses_exact_detail(monkeypatch, identity):
    # Untrusted listing values cannot consume unbounded identity-cache memory or replace a valid detail identity.
    instance, calls = reader(
        monkeypatch,
        [
            {"catalogs": [{"name": "catalog", "catalog_id": identity}]},
            {"catalog_id": "exact"},
        ],
    )
    monkeypatch.setattr(instance, "query", lambda *_: [{"catalog_name": "catalog"}])
    try:
        assert instance.read_page("catalogs")[0][0]["catalog_id"] == "exact"
        assert len(calls) == 2
    finally:
        instance.close()


def test_identity_cache_limit_is_independent_of_source_row_limit(monkeypatch):
    # Raising the supported extraction limit must not raise the memory held by identity acceleration.
    instance, calls = reader(
        monkeypatch,
        [
            {"catalogs": [{"name": str(i), "catalog_id": str(i)} for i in range(1001)]},
            {"catalog_id": "exact"},
        ],
    )
    instance.options = UnityCatalogConnectionOptions(sql_maximum_rows=1000000)
    monkeypatch.setattr(instance, "query", lambda *_: [{"catalog_name": "1000"}])
    try:
        assert instance.read_page("catalogs")[0][0]["catalog_id"] == "exact"
        assert len(instance._identity_indexes[("catalogs", None, None)].rows) == 1000
        assert len(calls) == 2
    finally:
        instance.close()
