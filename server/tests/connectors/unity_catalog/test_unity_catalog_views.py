"""View metadata and declared dependencies are distinct from SQL text and runtime lineage."""

from unittest.mock import MagicMock

import pytest
from pydantic import JsonValue

from app.connectors.errors import ConnectorPermissionError
from app.connectors.lineage import LineageIdentity
from app.connectors.models import DiscoveryScope
from app.unity_catalog.connector.lineage import UnityDependencyLineageProvider
from app.unity_catalog.connector.mapping import (
    UnityCatalogSyncPolicy,
    column_assets,
    object_kind,
    provider_identity,
    qualified_name,
    table_asset,
)
from tests.connectors.unity_catalog.test_unity_catalog_connector import (
    connector,
    fake_catalog_client,
)


def view(**values):
    # Minimal view metadata deliberately omits optional comments, SQL text and column types.
    return {
        "name": "summary",
        "table_id": "stable-view",
        "table_type": "VIEW",
        "columns": [{"name": "id"}],
        **values,
    }


@pytest.mark.parametrize("kind", ["VIEW", "MATERIALIZED_VIEW", "METRIC_VIEW"])
def test_view_kind_definition_opt_in_and_optional_columns(kind):
    # Provider kind survives normalization; SQL text is absent unless explicitly authorized.
    value = view(
        table_type=kind, view_definition="select sensitive_text from secret_source"
    )
    item = table_asset("source", "main", "sales", value, include_relationships=True)
    assert item.asset_type_code == "view"
    assert item.attributes == {"view_type": kind}
    assert "view_definition" not in (item.metadata_json or {})
    opted = table_asset(
        "source",
        "main",
        "sales",
        value,
        include_relationships=True,
        include_view_definitions=True,
    )
    assert (
        opted.metadata_json
        and opted.metadata_json["view_definition"] == value["view_definition"]
    )
    columns = list(
        column_assets("source", "main", "sales", value, include_relationships=True)
    )
    assert columns[0].attributes == {}
    assert columns[0].description is None
    assert columns[0].parent_external_qualified_name == item.external_qualified_name
    renamed = table_asset(
        "source",
        "main",
        "sales",
        view(name="renamed", table_type=kind),
        include_relationships=True,
    )
    renamed_columns = list(
        column_assets(
            "source",
            "main",
            "sales",
            view(name="renamed", table_type=kind),
            include_relationships=True,
        )
    )
    assert renamed_columns[0].external_id == columns[0].external_id
    assert renamed.external_id == item.external_id
    assert renamed.external_qualified_name != item.external_qualified_name
    assert UnityCatalogSyncPolicy("source", DiscoveryScope(), {}).identity(item) == (
        "main",
        provider_identity("object", "stable-view"),
    )


def test_view_only_discovery_and_scope_gate():
    # View discovery is independent of the table switch and cannot traverse an excluded schema.
    fake = fake_catalog_client()
    fake.list_tables.return_value = iter(
        [view(columns=[{"name": "id", "type_name": "LONG"}])]
    )
    actual = connector(fake)
    batches = list(actual.discover(DiscoveryScope(include_tables=False)))
    assert batches[-1].is_complete
    assert [a.asset_type_code for b in batches for a in b.assets] == [
        "catalog",
        "schema",
        "view",
        "column",
    ]
    fake = fake_catalog_client()
    actual = connector(fake)
    actual.container_filter = lambda item: item.asset_type_code != "schema"
    batches = list(actual.discover(DiscoveryScope()))
    fake.list_tables.assert_not_called()
    assert not any(a.asset_type_code == "view" for b in batches for a in b.assets)


@pytest.mark.parametrize("unknown", [False, True])
def test_absent_columns_preserve_view_without_deletion_coverage_and_unknown_types(
    unknown,
):
    # Unknown objects and unavailable output columns cannot become tables or prove missing assets.
    fake = fake_catalog_client()
    fake.list_tables.return_value = iter(
        [view(columns=None)]
        + ([{"name": "unknown", "table_type": "FUTURE_TYPE"}] if unknown else [])
    )
    batches = list(connector(fake).discover(DiscoveryScope()))
    assert not batches[-1].is_complete
    assert any(a.asset_type_code == "view" for b in batches for a in b.assets)
    assert not any(a.name == "unknown" for b in batches for a in b.assets)
    assert object_kind("FUTURE_TYPE") is None
    if not unknown:
        assert not any(
            "Unsupported" in warning for batch in batches for warning in batch.warnings
        )


def test_disabled_views_cannot_mark_view_columns_missing():
    # Missing detection respects the requested table/view switches independently.
    policy = UnityCatalogSyncPolicy("source", DiscoveryScope(include_views=False), {})
    owner: dict[str, JsonValue] = {
        "connector_type": "unity_catalog",
        "scope_root": "main",
        "container_type": "view",
    }
    assert not policy.includes_missing(
        "view", qualified_name("source", "main", "sales", "summary"), owner, {"main"}
    )
    assert not policy.includes_missing(
        "column",
        qualified_name("source", "main", "sales", "summary", "id"),
        owner,
        {"main"},
    )


def provider(metadata):
    # The adapter sees only selected identities; the resolver remains responsible for both endpoint policies.
    client = MagicMock()
    return UnityDependencyLineageProvider(client, "source", metadata), client


def dependencies(*names):
    return {"dependencies": [{"table": {"table_full_name": name}} for name in names]}


def test_declared_direction_duplicates_cycles_and_no_sql_parsing():
    # Direct observations can form a cycle; no recursive graph expansion or SQL inference occurs.
    a, b = [qualified_name("source", "main", "sales", n) for n in ("a", "b")]
    p, client = provider(
        {
            a: {
                "table_type": "VIEW",
                "view_dependencies": dependencies("main.sales.b", "main.sales.b"),
            },
            b: {
                "table_type": "VIEW",
                "view_dependencies": dependencies("main.sales.a"),
            },
        }
    )
    pages = list(
        p.fetch(
            tuple(LineageIdentity(qualified_name=n) for n in (a, b)),
            is_cancelled=lambda: False,
            timeout_seconds=30,
        )
    )
    rows = [r for page in pages for r in page.observations]
    assert [(r.upstream.qualified_name, r.downstream.qualified_name) for r in rows] == [
        (b, a),
        (b, a),
        (a, b),
    ]
    assert rows[0].key() == rows[1].key()
    assert pages[-1].complete
    client.get_table.assert_not_called()


def test_unavailable_dependencies_and_permission_failure_are_not_empty_success():
    # Older providers and inaccessible selected objects preserve prior evidence instead of claiming complete coverage.
    name = qualified_name("source", "main", "sales", "a")
    p, client = provider({})
    client.get_table.return_value = {
        "table_type": "VIEW",
        "view_definition": "select * from main.sales.b",
    }
    page = list(
        p.fetch(
            (LineageIdentity(qualified_name=name),),
            is_cancelled=lambda: False,
            timeout_seconds=30,
        )
    )[-1]
    assert page.status == "unavailable" and not page.observations and not page.complete
    client.get_table.side_effect = ConnectorPermissionError()
    assert (
        list(
            p.fetch(
                (LineageIdentity(qualified_name=name),),
                is_cancelled=lambda: False,
                timeout_seconds=30,
            )
        )[-1].status
        == "permission_denied"
    )


def test_declared_empty_partial_and_cancelled_coverage():
    # Empty declared lists are successful evidence, while malformed identities and interrupted work remain incomplete.
    name = qualified_name("source", "main", "sales", "a")
    p, _ = provider({name: {"table_type": "VIEW", "view_dependencies": dependencies()}})
    identity = (LineageIdentity(qualified_name=name),)
    assert list(p.fetch(identity, is_cancelled=lambda: False, timeout_seconds=30))[
        -1
    ].complete
    assert (
        list(p.fetch(identity, is_cancelled=lambda: True, timeout_seconds=30))[
            -1
        ].status
        == "cancelled"
    )
    p.metadata[name]["view_dependencies"] = dependencies("unqualified")
    page = list(p.fetch(identity, is_cancelled=lambda: False, timeout_seconds=30))[-1]
    assert page.status == "partial" and not page.observations


def test_mixed_table_view_pagination_uses_one_provider_endpoint():
    # Views returned after a continuation token must not disappear from mixed table inventory.

    from tests.connectors.unity_catalog.test_unity_catalog_connector import (
        client,
        response,
        using_transport,
    )

    rest = client()
    pages = iter(
        [
            {
                "tables": [{"name": "physical", "table_type": "EXTERNAL"}],
                "next_page_token": "views",
            },
            {"tables": [view()]},
        ]
    )
    requests = []

    def page(request):
        # Capture one request per page without replacing the pagination implementation.
        requests.append(request)
        return response(next(pages))

    with using_transport(rest, page):
        values = list(
            rest.list_tables("main", "sales", include_columns=True, max_results=1)
        )
    assert [object_kind(row["table_type"]) for row in values] == ["table", "view"]
    assert len(requests) == 2


def test_transient_dependency_read_retries_once_without_expanding_scope():
    # A transient provider read may retry the selected identity, never discover its references.
    from app.connectors.errors import ConnectorConnectionError

    name = qualified_name("source", "main", "sales", "a")
    p, client = provider({})
    client.get_table.side_effect = [
        ConnectorConnectionError(),
        {
            "table_type": "VIEW",
            "view_dependencies": dependencies("main.sales.physical"),
        },
    ]
    pages = list(
        p.fetch(
            (LineageIdentity(qualified_name=name),),
            is_cancelled=lambda: False,
            timeout_seconds=30,
        )
    )
    assert pages[-1].complete and len(pages[-1].observations) == 1
    assert client.get_table.call_count == 2
    assert all(
        call.args == ("main.sales.a",) for call in client.get_table.call_args_list
    )


def test_databricks_metadata_allowlist_and_provider_timestamps():
    # Provider context enriches Tables without copying people, storage paths, arbitrary properties or SQL.
    item = table_asset(
        "source",
        "main",
        "sales",
        view(
            metastore_id="metastore-a",
            data_source_format="DELTA",
            created_at=1700000000000,
            updated_at=1700000001000,
            owner="private-person",
            storage_location="private-location",
            properties={"private": "value"},
            view_definition="private-definition",
        ),
        include_relationships=True,
    )
    assert item.metadata_json == {
        "table_type": "VIEW",
        "table_id": "stable-view",
        "metastore_id": "metastore-a",
        "data_source_format": "DELTA",
        "provider_created_at_ms": 1700000000000,
        "provider_updated_at_ms": 1700000001000,
    }


@pytest.mark.parametrize("dependency", ["{}", "missing", "null", "empty"])
def test_databricks_missing_dependency_evidence_is_not_empty_success(dependency):
    # Databricks may return an empty container even when the documented dependency field exists.
    name = qualified_name("source", "main", "sales", "report")
    values = {"table_type": "VIEW"}
    if dependency != "missing":
        values["view_dependencies"] = {
            "{}": {},
            "null": None,
            "empty": dependencies(),
        }[dependency]
    p, client = provider({name: values})
    client.get_table.return_value = values
    result = list(
        p.fetch(
            (LineageIdentity(qualified_name=name),),
            is_cancelled=lambda: False,
            timeout_seconds=30,
        )
    )[-1]
    assert not result.observations
    assert result.complete is (dependency == "empty")
    assert result.status == ("success" if dependency == "empty" else "unavailable")


def test_quoted_dependencies_use_rest_only_and_preserve_endpoint_case():
    # Selected dependency reads use authenticated metadata GETs, never compute or scope expansion.
    from tests.connectors.unity_catalog.test_unity_catalog_connector import (
        TOKEN,
        client,
        response,
        using_transport,
    )

    rest = client()
    upstream = qualified_name("source", "other.catalog", "Sale`s", "Physical")
    downstream = qualified_name("source", "main", "sales", "Report.with`tick")
    calls = []

    def detail(request):
        calls.append(request)
        assert request.method == "GET" and not request.content
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        assert request.url.path.startswith("/api/2.1/unity-catalog/tables/")
        return response(
            view(
                name="Report.with`tick",
                metastore_id="metastore-a",
                view_dependencies=dependencies("`other.catalog`.`Sale``s`.Physical"),
            )
        )

    p = UnityDependencyLineageProvider(
        rest,
        "source",
        {
            upstream: {"table_id": "physical", "metastore_id": "metastore-a"},
            downstream: {"table_type": "VIEW", "metastore_id": "metastore-a"},
        },
    )
    with using_transport(rest, detail):
        result = list(
            p.fetch(
                (LineageIdentity(qualified_name=downstream),),
                is_cancelled=lambda: False,
                timeout_seconds=30,
            )
        )[-1]
    assert result.complete and len(result.observations) == 1
    edge = result.observations[0]
    assert edge.upstream.qualified_name == upstream
    assert edge.upstream.external_id == provider_identity("object", "physical")
    assert edge.downstream.qualified_name == downstream
    assert len(calls) == 1
    assert calls[0].url.path.endswith("/main.sales.`Report.with``tick`")


@pytest.mark.parametrize("changed", ["detail", "upstream"])
def test_declared_dependencies_cannot_bridge_different_metastores(changed):
    # Equal native IDs or names are not evidence that two metastore registrations refer to the same objects.
    a, b = [qualified_name("source", "main", "sales", n) for n in ("a", "b")]
    p, client = provider(
        {
            a: {"table_type": "VIEW", "metastore_id": "metastore-a"},
            b: {
                "table_id": "physical",
                "metastore_id": "metastore-b"
                if changed == "upstream"
                else "metastore-a",
            },
        }
    )
    client.get_table.return_value = view(
        metastore_id="metastore-b" if changed == "detail" else "metastore-a",
        view_dependencies=dependencies("main.sales.b"),
    )
    page = list(
        p.fetch(
            (LineageIdentity(qualified_name=a),),
            is_cancelled=lambda: False,
            timeout_seconds=30,
        )
    )[-1]
    assert not page.observations and not page.complete
    assert page.status in {"partial", "unavailable"}


@pytest.mark.parametrize(
    "name",
    ["main.sales", "main.sales.a.extra", "`main.sales.a", "main..a", "main.`sales`.``"],
)
def test_malformed_dependency_names_remain_incomplete(name):
    # Reject ambiguous identities rather than attaching a dependency to a similarly named Asset.
    target = qualified_name("source", "main", "sales", "report")
    p, _ = provider(
        {target: {"table_type": "VIEW", "view_dependencies": dependencies(name)}}
    )
    page = list(
        p.fetch(
            (LineageIdentity(qualified_name=target),),
            is_cancelled=lambda: False,
            timeout_seconds=30,
        )
    )[-1]
    assert page.status == "partial" and not page.complete and not page.observations


def test_discovery_and_lineage_never_call_sql_or_compute_endpoints():
    # The normal adapter path is restricted to metadata GETs even with lineage enabled.
    from tests.connectors.unity_catalog.test_unity_catalog_connector import (
        TOKEN,
        client,
        response,
        using_transport,
    )

    rest = client()
    actual = connector(rest)
    calls = []

    def metadata(request):
        calls.append(request)
        assert request.method == "GET" and not request.content
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        path = request.url.path
        root = "/api/2.1/unity-catalog/"
        assert path in {
            root + "catalogs",
            root + "schemas",
            root + "tables",
            root + "tables/main.sales.summary",
        }
        return response(
            {
                root + "catalogs": {"catalogs": [{"name": "main"}]},
                root + "schemas": {"schemas": [{"name": "sales"}]},
                root + "tables": {
                    "tables": [view(columns=[{"name": "id", "type_name": "LONG"}])]
                },
                root + "tables/main.sales.summary": view(
                    catalog_name="main",
                    schema_name="sales",
                    columns=[{"name": "id", "type_name": "LONG"}],
                    view_dependencies=dependencies("main.sales.physical"),
                ),
            }[path]
        )

    with using_transport(rest, metadata):
        batches = list(actual.discover(DiscoveryScope()))
        assert batches[-1].is_complete
        pages = list(
            actual.lineage_provider().fetch(
                tuple(
                    LineageIdentity(
                        qualified_name=item.external_qualified_name,
                        external_id=item.external_id,
                    )
                    for batch in batches
                    for item in batch.assets
                    if item.asset_type_code == "view"
                ),
                is_cancelled=lambda: False,
                timeout_seconds=30,
            )
        )
    assert len(calls) == 5 and pages[-1].complete
    assert len(pages[-1].observations) == 1
