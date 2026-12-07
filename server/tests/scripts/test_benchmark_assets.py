"""Guard capacity fixtures and ensure benchmark receipts cannot hide failures."""

import asyncio
from argparse import Namespace
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from scripts import benchmark_assets as benchmark


@pytest.mark.parametrize(
    "index,value",
    [(0, "marketplace"), (1, "other"), (2, "192.0.2.1"), (5, ""), (6, "10s")],
)
def test_guard_rejects_non_owned_targets(monkeypatch, index, value):
    # A loopback-looking URL is not sufficient authority to seed retained data.
    monkeypatch.setenv("ENV", "test")
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setattr(
        benchmark, "engine", SimpleNamespace(url=SimpleNamespace(host="127.0.0.1"))
    )
    identity = [
        "marketplace_asset_capacity_test",
        "marketplace",
        "127.0.0.1",
        55485,
        "16.15",
        "marketplace-f05-benchmark",
        "5s",
    ]
    identity[index] = value
    connection = MagicMock()
    connection.execute.return_value.one.return_value = identity
    with pytest.raises(ValueError, match="exact F05"):
        benchmark.guard(connection)


def test_seed_refuses_nonempty_catalogue_before_any_write():
    # Reruns require a fresh fixture; the script never resets a prior benchmark.
    connection = MagicMock()
    connection.scalar.return_value = 1
    with pytest.raises(ValueError, match="populated"):
        benchmark.seed_population(connection, 1000000)
    connection.execute.assert_not_called()


def test_failed_or_slow_samples_cannot_pass():
    # Failure latency still contributes to percentiles and throughput.
    samples = [
        benchmark.Sample(latency_ms=10, status=200),
        benchmark.Sample(latency_ms=5001, status=500, error="57014"),
    ]
    result = benchmark.summarize(samples, 6, False)
    assert result["samples"] == 2 and result["p95_ms"] == 5001
    assert result["errors"] == 1 and result["sql_timeouts"] == 1
    assert result["passed"] is False
    assert (
        benchmark.summarize([benchmark.Sample(latency_ms=1001, status=200)], 2, False)[
            "passed"
        ]
        is False
    )


def test_independent_marker_contracts_reject_wrong_results():
    # Exact counts/IDs are known from the seed, not inferred from the query under test.
    rare = next(item for item in benchmark.workloads(1000000) if item.name == "rare")
    benchmark.assert_result(
        rare, benchmark.Sample(status=200, total=1, ids=[999999]), 1000000
    )
    with pytest.raises(AssertionError):
        benchmark.assert_result(
            rare, benchmark.Sample(status=200, total=1, ids=[1]), 1000000
        )
    empty = next(item for item in benchmark.workloads(1000000) if item.name == "empty")
    with pytest.raises(AssertionError):
        benchmark.assert_result(
            empty, benchmark.Sample(status=200, total=1, ids=[1]), 1000000
        )


def test_source_and_broad_search_totals_are_independent():
    # The receipt must reject plausible pages with an incorrect filtered total.
    cases = {item.name: item for item in benchmark.workloads(5000)}
    for name in ("source", "source-type", "substring", "substring-deep"):
        with pytest.raises(AssertionError):
            benchmark.assert_result(
                cases[name], benchmark.Sample(status=200, total=4900, ids=[1]), 5000
            )


def test_unknown_workload_cannot_be_silently_omitted():
    # A typo alongside a real workload must not qualify an incomplete selection.
    with pytest.raises(ValueError, match="Unknown workloads: raer"):
        asyncio.run(benchmark.measure(5000, Namespace(workloads=["rare", "raer"])))


def test_recreated_pool_releases_resources():
    # Cold trials measure the recreated pool; disposal must not reconnect to the old pool.
    from sqlalchemy import create_engine
    from sqlalchemy.pool import QueuePool

    # No SQL is executed: this exercises SQLAlchemy pool replacement, not PostgreSQL semantics.
    configured = create_engine("postgresql+psycopg://", poolclass=QueuePool)
    with benchmark.Telemetry(configured) as telemetry:
        old_pool = configured.pool
        configured.dispose()
        assert configured.pool is not old_pool
        assert telemetry.acquire.__self__ is configured.pool
    configured.dispose()
