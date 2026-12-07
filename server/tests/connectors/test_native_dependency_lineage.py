"""Native dependency contracts remain bounded and never invent links from definitions or names."""

from time import monotonic
from typing import cast

import pytest

from app.connectors.lineage import (
    LineageCapability,
    LineageIdentity,
    LineageObservation,
)
from app.connectors.native_lineage import (
    DependencyCoverageError,
    NativeDependencyProvider,
    checkpoint,
    identity_parts,
)
from app.connectors.registry import ConnectorRegistry, create_default_registry


@pytest.fixture
def native_registry(connector_registry_drivers: None) -> ConnectorRegistry:
    # Shared lineage tests remain independent of adapter-driver availability.
    return create_default_registry()


def observation(index=0):
    # Qualified endpoints represent datasets already resolved later by the shared importer.
    return LineageObservation(
        upstream=LineageIdentity(
            qualified_name=f"test://source/db/schema/table{index}"
        ),
        downstream=LineageIdentity(qualified_name="test://source/db/schema/view"),
    )


def provider(reader):
    # A controlled native reader exercises paging independently of database credentials.
    return NativeDependencyProvider(
        LineageCapability(
            supported=True, provider="test_native", granularity=["table", "view"]
        ),
        reader,
    )


@pytest.mark.parametrize("count", [0, 1, 100, 101, 200])
def test_native_paging_marks_only_the_terminal_page_complete(count):
    # Exact page boundaries must still advertise authoritative completion of this read.
    pages = list(
        provider(lambda *_: iter(observation(n) for n in range(count))).fetch(
            (), is_cancelled=lambda: False, timeout_seconds=5
        )
    )
    assert sum(len(page.observations) for page in pages) == count
    assert pages[-1].complete
    assert all(not page.complete for page in pages[:-1])
    assert all(len(page.observations) <= 100 for page in pages)


def test_duplicate_observations_collapse_before_persistence():
    # Upstream and downstream queries may report the same declared relationship.
    pages = list(
        provider(lambda *_: iter([observation(), observation()])).fetch(
            (), is_cancelled=lambda: False, timeout_seconds=5
        )
    )
    assert len(pages[0].observations) == 1


@pytest.mark.parametrize(
    "status", ["partial", "permission_denied", "unavailable", "unsupported"]
)
def test_failed_read_keeps_observed_edges_but_never_claims_complete(status):
    # Partial collection remains additive and cannot authorize retirement of existing evidence.
    def read(*_):
        yield observation()
        raise DependencyCoverageError(status, "fixed_diagnostic")

    page = list(
        provider(read).fetch((), is_cancelled=lambda: False, timeout_seconds=5)
    )[0]
    assert page.status == status
    assert not page.complete
    assert len(page.observations) == 1
    assert page.diagnostic == "fixed_diagnostic"


def test_cancelled_reader_is_not_invoked():
    # Cancellation must stop source requests before any business metadata is read.
    def read(*_):
        pytest.fail("cancelled collection contacted source")

    page = list(provider(read).fetch((), is_cancelled=lambda: True, timeout_seconds=5))[
        0
    ]
    assert page.status == "cancelled"
    assert not page.complete


def test_expired_budget_reports_partial():
    # A timeout is incomplete discovery rather than successful empty lineage.
    with pytest.raises(DependencyCoverageError, match="dependency_collection_timeout"):
        checkpoint(lambda: False, monotonic() - 1)


@pytest.mark.parametrize(
    "uri",
    [
        "test://other/db/schema/view",
        "test://source/db/schema",
        "test://source/db/schema/a%2fb",
    ],
)
def test_native_identity_rejects_wrong_source_or_noncanonical_locator(uri):
    # Names cannot escape the configured source or create ambiguous path interpretations.
    with pytest.raises(DependencyCoverageError):
        identity_parts(LineageIdentity(qualified_name=uri), "test", "source", 3)


def test_native_identity_preserves_encoded_identifier():
    # Spaces, slashes and punctuation inside identifiers remain a single path component.
    value = LineageIdentity(qualified_name="test://source/db/schema/a%2Fb%20name")
    assert identity_parts(value, "test", "source", 3) == ("db", "schema", "a/b name")


def test_mongodb_declared_pipeline_positions_only():
    # Literal expressions that happen to resemble aggregation stages are not dependencies.
    pytest.importorskip(
        "pymongo",
        reason="MongoDB lineage tests require the pymongo driver",
        exc_type=ModuleNotFoundError,
    )
    from app.connectors.mongodb.lineage import dependencies

    pipeline = [
        {"$lookup": {"from": "customers", "pipeline": [{"$unionWith": "history"}]}},
        {"$facet": {"joined": [{"$graphLookup": {"from": "parents"}}]}},
        {
            "$project": {
                "literal": {"$literal": {"$lookup": {"from": "not_a_dependency"}}}
            }
        },
    ]
    assert dependencies(pipeline) == {"customers", "history", "parents"}


@pytest.mark.parametrize(
    "pipeline",
    [
        [{"$lookup": {"from": {"db": "external", "coll": "private"}}}],
        [{"$unionWith": "$dynamic"}],
        [{"$facet": []}],
        "not a pipeline",
    ],
)
def test_mongodb_unsupported_shapes_are_not_successful_empty(pipeline):
    # Unsupported source-declared namespaces require an explicit incomplete outcome.
    pytest.importorskip(
        "pymongo",
        reason="MongoDB lineage tests require the pymongo driver",
        exc_type=ModuleNotFoundError,
    )
    from app.connectors.mongodb.lineage import dependencies

    with pytest.raises(DependencyCoverageError):
        dependencies(pipeline)


@pytest.mark.parametrize(
    "connector", ["mysql", "postgresql", "sql_server", "oracle", "duckdb", "mongodb"]
)
def test_registered_native_capabilities(connector, native_registry):
    # Configuration and execution obtain the same capability from the registered adapter.
    capability = native_registry.lineage_capability(connector)
    assert capability.supported
    assert "view" in capability.granularity
    assert not capability.fixture_available


def test_mariadb_does_not_inherit_mysql_dependency_claim(native_registry):
    # Wire compatibility does not establish an equivalent metadata dependency catalog.
    capability = native_registry.lineage_capability("mariadb")
    assert not capability.supported
    assert "MariaDB" in capability.reason


def test_duckdb_native_direction_uses_view_consumer_and_rejects_ambiguous_oids():
    # Native dependency OIDs point upstream-to-consumer; FK/table records are never substituted for view lineage.
    pytest.importorskip(
        "duckdb",
        reason="DuckDB lineage tests require the duckdb driver",
        exc_type=ModuleNotFoundError,
    )
    from contextlib import nullcontext
    from types import SimpleNamespace

    from app.connectors.duckdb_quack.connector import DuckDBQuackMetadataConnector
    from app.connectors.duckdb_quack.lineage import QUERY
    from app.connectors.duckdb_quack.lineage import provider as duck_provider

    row = {
        "down_database": "db",
        "down_schema": "reporting",
        "down_name": "customer_view",
        "dependency_oid": 10,
        "up_database": "db",
        "up_schema": "insurance",
        "up_name": "customers",
        "up_kind": "table",
        "down_matches": 1,
        "up_matches": 1,
    }
    adapter = SimpleNamespace(
        source="source",
        _connect=lambda: nullcontext(None),
        _rows=lambda *_args, **_kwargs: iter([row]),
    )
    identity = LineageIdentity(
        qualified_name="duckdb://source/db/reporting/customer_view"
    )
    pages = list(
        duck_provider(cast(DuckDBQuackMetadataConnector, adapter)).fetch(
            (identity,), is_cancelled=lambda: False, timeout_seconds=5
        )
    )
    assert pages[0].complete
    assert (
        pages[0].observations[0].upstream.qualified_name
        == "duckdb://source/db/insurance/customers"
    )
    assert pages[0].observations[0].downstream.qualified_name == identity.qualified_name
    assert "d.refobjid=v.view_oid" in QUERY
    assert "d.deptype='n'" in QUERY
    row["up_matches"] = 2
    pages = list(
        duck_provider(cast(DuckDBQuackMetadataConnector, adapter)).fetch(
            (identity,), is_cancelled=lambda: False, timeout_seconds=5
        )
    )
    assert pages[0].status == "partial"
    assert not pages[0].observations
