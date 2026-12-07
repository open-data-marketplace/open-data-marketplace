"""Approved-schema windows retain independent native population results."""

from copy import deepcopy
from typing import cast

import pytest
from pydantic import SecretStr

from app.connectors.errors import ConnectorCancelledError, ConnectorPermissionError
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.sql_warehouse.metadata import NativeMetadataReader


def reader(monkeypatch):
    # Same-named tables exercise exact schema attachment and identity isolation.
    instance = NativeMetadataReader(
        "fixture", 443, SecretStr("fixture"), UnityCatalogConnectionOptions(), None
    )
    tables = [
        {
            "table_catalog": "main",
            "table_schema": schema,
            "table_name": "records",
            "table_type": "MANAGED",
            "comment": schema,
        }
        for schema in ("one", "two")
    ]
    columns = [
        {
            **table,
            "column_name": "id",
            "ordinal_position": "1",
            "data_type": "BIGINT",
            "is_nullable": "NO",
        }
        for table in tables
    ]
    calls = []

    def query(statement, parameters):
        # Scope identifiers stay bound and every returned field originates in SQL.
        calls.append((statement, parameters))
        rows = columns if ".columns " in statement else tables
        values = {p["name"]: p["value"] for p in parameters}
        return deepcopy(
            [
                row
                for row in rows
                if "schema" not in values or row["table_schema"] == values["schema"]
            ]
        )

    monkeypatch.setattr(instance, "query", query)
    monkeypatch.setattr(
        instance,
        "_identity_batch",
        lambda operation, catalog, schema, names, **kwargs: {
            name: {"table_id": schema + "." + name} for name in names
        },
    )
    return instance, calls


def test_approved_window_matches_independent_reads(monkeypatch):
    # Communication changes must preserve complete normalized metadata and opaque identities.
    instance, calls = reader(monkeypatch)
    try:
        expected = [
            instance.read_page("tables", catalog="main", schema=s)
            for s in ("one", "two")
        ]
        assert len(calls) == 4
        calls.clear()
        instance.prepare_schema_batch("main", ["one", "two"])
        actual = [
            instance.read_page("tables", catalog="main", schema=s)
            for s in ("one", "two")
        ]
        assert actual == expected
        assert len(calls) == 2
        assert all(
            "table_schema IN (:schema_0,:schema_1)" in statement
            for statement, _ in calls
        )
    finally:
        instance.close()


@pytest.mark.parametrize("failure", ["full", "foreign", "denied"])
def test_uncertain_window_retains_namespace_reads(monkeypatch, failure):
    # Ambiguous evidence cannot poison independently readable sibling populations.
    instance, calls = reader(monkeypatch)
    original = instance.query

    def uncertain(statement, parameters):
        # Fail only the bulk optimization and retain the ordinary SQL namespace path.
        if " IN (:schema_" in statement:
            if failure == "denied":
                raise ConnectorPermissionError()
            row = {
                "table_catalog": "foreign" if failure == "foreign" else "main",
                "table_schema": "one",
                "table_name": "records",
            }
            return [row] * (500 if failure == "full" else 1)
        return original(statement, parameters)

    monkeypatch.setattr(instance, "query", uncertain)
    try:
        instance.prepare_schema_batch("main", ["one", "two"])
        rows, token = instance.read_page("tables", catalog="main", schema="one")
        assert token is None and rows[0]["table_id"] == "one.records"
        rows, _ = instance.read_page("tables", catalog="main", schema="two")
        assert rows[0]["comment"] == "two"
        assert len(calls) == 4
    finally:
        instance.close()


def test_cancellation_never_becomes_fallback(monkeypatch):
    # Cancellation stops execution instead of retrying another extraction shape.
    instance, _ = reader(monkeypatch)
    monkeypatch.setattr(
        instance, "query", lambda *_: (_ for _ in ()).throw(ConnectorCancelledError())
    )
    try:
        instance.prepare_schema_batch("main", ["one", "two"])
        with pytest.raises(ConnectorCancelledError):
            instance.read_page("tables", catalog="main", schema="one")
    finally:
        instance.close()


def test_single_schema_keeps_independent_reads(monkeypatch):
    # A one-schema window cannot save statements and retains the original bounded namespace query.
    instance, calls = reader(monkeypatch)
    try:
        instance.prepare_schema_batch("main", ["one"])
        rows, _ = instance.read_page("tables", catalog="main", schema="one")
        assert rows[0]["table_id"] == "one.records"
        assert len(calls) == 2
        assert all("table_schema=:schema" in statement for statement, _ in calls)
    finally:
        instance.close()


def test_window_never_fetches_more_than_twenty_admitted_schemas(monkeypatch):
    # Even a wider caller input cannot expand the reader's bounded namespace window.
    instance, calls = reader(monkeypatch)
    try:
        instance.prepare_schema_batch(
            "main", ["one", "two", *[f"other_{i}" for i in range(40)]]
        )
        instance.read_page("tables", catalog="main", schema="one")
        assert len(calls) == 2
        for _, parameters in calls:
            assert len([p for p in parameters if p["name"].startswith("schema_")]) == 20
    finally:
        instance.close()


def test_orphan_column_discards_window(monkeypatch):
    # A column outside the window's table set must not be attached to a same-named table in another namespace.
    instance, _ = reader(monkeypatch)
    original = instance.query

    def query(statement, parameters):
        # Only the bulk response is inconsistent; independent namespace evidence remains healthy.
        if ".columns " in statement and " IN (:schema_" in statement:
            return [
                {
                    "table_catalog": "main",
                    "table_schema": "one",
                    "table_name": "unlisted",
                    "column_name": "wrong",
                }
            ]
        return original(statement, parameters)

    monkeypatch.setattr(instance, "query", query)
    try:
        instance.prepare_schema_batch("main", ["one", "two"])
        rows, _ = instance.read_page("tables", catalog="main", schema="one")
        columns = cast(list[dict[str, object]], rows[0]["columns"])
        assert columns[0]["name"] == "id"
        rows, _ = instance.read_page("tables", catalog="main", schema="two")
        assert rows[0]["comment"] == "two"
    finally:
        instance.close()


def test_failed_second_response_cannot_poison_healthy_sibling(monkeypatch):
    # A timeout after table success must discard the partial window before the next schema is read.
    from app.connectors.errors import ConnectorTimeoutError

    instance, _ = reader(monkeypatch)
    original = instance.query

    def query(statement, parameters):
        # Only the combined column request times out; independent sibling SQL remains available.
        if ".columns " in statement and " IN (:schema_" in statement:
            raise ConnectorTimeoutError()
        return original(statement, parameters)

    monkeypatch.setattr(instance, "query", query)
    try:
        instance.prepare_schema_batch("main", ["one", "two"])
        with pytest.raises(ConnectorTimeoutError):
            instance.read_page("tables", catalog="main", schema="one")
        rows, _ = instance.read_page("tables", catalog="main", schema="two")
        assert rows[0]["comment"] == "two"
    finally:
        instance.close()
