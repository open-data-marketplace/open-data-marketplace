"""Reproduce Assets HTTP capacity on a separately provisioned PostgreSQL fixture."""

from __future__ import annotations

import argparse
import asyncio
import contextvars
import hashlib
import importlib.metadata
import json
import math
import os
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import cast

import httpx2 as httpx
from fastapi import FastAPI
from pydantic import JsonValue
from sqlalchemy import Engine, event, text
from sqlalchemy.engine import Connection

from app.core.database import model_registry as _models  # noqa: F401

# isort: split

from sqlalchemy.orm import Session

from app.assets.router import router
from app.assets.service import _inventory_search_memory
from app.core.config import database_settings
from app.core.database.migrations import require_current_revision
from app.core.database.session import engine
from app.core.security import create_session_token

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "test-results" / "f05-assets"
DATABASES = {"marketplace_asset_capacity_test", "marketplace_asset_small_test"}
SEED_VERSION = 1
# These are provisional capacity targets, not a change to the production statement budget.
TARGETS = {
    "ordinary_p95_ms": 1000,
    "expensive_p95_ms": 3000,
    "statement_ms": 5000,
    "application_peak_rss_kb": 1024 * 1024,
}
_sample: contextvars.ContextVar[Sample | None] = contextvars.ContextVar(
    "asset_capacity_sample", default=None
)


def write_json(path: Path, value: object) -> None:
    """Keep fixture configuration and raw measurements outside maintained documentation."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, default=str) + "\n")


def guard(connection: Connection) -> dict[str, JsonValue]:
    """Require an explicit owned fixture, never infer safety from a database name alone."""
    identity = connection.execute(
        text(
            "SELECT current_database(),current_user,host(inet_server_addr()),"
            "inet_server_port(),current_setting('server_version'),"
            "current_setting('cluster_name'),current_setting('statement_timeout')"
        )
    ).one()
    if (
        os.environ.get("ENV") != "test"
        or os.environ.get("PYTHON_DOTENV_DISABLED") != "1"
        or engine.url.host not in {"127.0.0.1", "localhost"}
        or identity[0] not in DATABASES
        or identity[1] != "marketplace"
        or identity[2] not in {"127.0.0.1", "::1"}
        or identity[5] != "marketplace-f05-benchmark"
        or identity[6] != "5s"
    ):
        raise ValueError(
            "Requires ENV=test, disabled dotenv, marketplace account, exact F05 test database, "
            "loopback cluster_name=marketplace-f05-benchmark and unchanged 5s statement_timeout"
        )
    return dict(
        zip(
            ("database", "role", "address", "port", "postgresql", "cluster", "budget"),
            identity,
            strict=True,
        )
    )


def seed_population(connection: Connection, count: int) -> None:
    """Bulk-load synthetic physical metadata only into a migrated, empty owned fixture."""
    if count < 5000 or count % 1000:
        raise ValueError("Asset count must be a multiple of 1000, at least 5000")
    if connection.scalar(text("SELECT count(*) FROM asset")):
        raise ValueError(
            "Refusing to seed a populated Asset catalogue; provision a fresh fixture"
        )
    # The installed metamodel and schema remain authoritative; no runtime tables or constraints are bypassed.
    connection.execute(
        text(
            """INSERT INTO users(id,username,password,email,role,is_disabled,session_version)
            VALUES (1,'capacity-owner','!unusable','owner@example.invalid','admin',false,0),
            (2,'capacity-reader','!unusable','reader@example.invalid','guest',false,0),
            (3,'capacity-disabled','!unusable','disabled@example.invalid','guest',true,0),
            (4,'capacity-revoked','!unusable','revoked@example.invalid','guest',false,1)"""
        )
    )
    connection.execute(
        text(
            """INSERT INTO domain(id,name,description,functional_owner_id)
            SELECT i,'Capacity Domain '||i,'Synthetic governance domain',1
            FROM generate_series(1,10) i"""
        )
    )
    connection.execute(
        text(
            """INSERT INTO source_system(id,code,name,source_type,environment,data_domain_id)
            SELECT i,'capacity-'||i,'Capacity Source '||i,
            (ARRAY['postgresql','mysql','databricks','s3'])[(i-1)%4+1],
            (ARRAY['development','test','production'])[(i-1)%3+1],
            CASE WHEN i%20=0 THEN NULL ELSE (i-1)%10+1 END
            FROM generate_series(1,40) i"""
        )
    )
    # Integer formulas give the same names, widths, statuses and physical graph on every seed.
    # 40 databases, 400 schemas, ~10% tables, 80% columns and 10% files at million-Asset scale.
    statement = text(
        """INSERT INTO asset(id,asset_type_id,name,display_name,description,status,origin,
            source_system_id,external_id,external_qualified_name,metadata_json,
            effective_data_domain_id,assignment_resolved_at,resolved_domain_kind,
            scan_eligible,first_discovered_at,last_seen_at,created_at,updated_at)
            SELECT i,t.id,
            CASE WHEN i=:n-1 THEN 'capacity-needle-314159'
                 WHEN i=:n-2 THEN 'CAFÉ_asset_marker'
                 WHEN i=:n-3 THEN 'literal_100%/marker'
                 WHEN kind='column' THEN
                   (ARRAY['customer_id','policy_number','premium_amount','claim_id',
                          'invoice_total','source_date','country_code','status_code'])[i%8+1]
                 ELSE kind||'_'||(ARRAY['customer','policy','premium','claim',
                     'invoice','source','country','status'])[i%8+1]||'_'||lpad(i::text,7,'0') END,
            CASE WHEN i%3=0 THEN 'Display '||kind||' '||i ELSE NULL END,
            CASE WHEN i%4=0 THEN NULL ELSE 'Synthetic description '||
                string_agg(md5(i::text||':'||j::text),'' ORDER BY j) END,
            (CASE WHEN i%100<90 THEN 'active' WHEN i%100<95 THEN 'deprecated'
                  WHEN i%100<98 THEN 'archived' ELSE 'missing' END)::asset_status,
            (CASE WHEN i%10=0 THEN 'manual' ELSE 'discovered' END)::asset_origin,
            s.id,'capacity:'||i,'source_'||s.id||'.namespace_'||i%10||'.'||kind||'_'||i,
            jsonb_build_object('seed',:version,'ordinal',i,'native_type','VARCHAR(180)',
                'provider_payload',string_agg(md5('meta:'||i::text||':'||j::text),'' ORDER BY j)),
            s.data_domain_id,TIMESTAMP '2026-01-01',
            CASE WHEN s.data_domain_id IS NULL THEN 'enterprise_shared' ELSE 'domain' END,
            i%50<>0,TIMESTAMP '2026-01-01',TIMESTAMP '2026-01-01',
            TIMESTAMP '2026-01-01',TIMESTAMP '2026-01-01'
            FROM (
              SELECT i,
                CASE WHEN i<=40 THEN 'database' WHEN i<=440 THEN 'schema'
                     WHEN i<=:n/10 THEN 'table' WHEN i<=:n*9/10 THEN 'column' ELSE 'file' END kind,
                CASE WHEN i>:n/10 AND i<=:n*9/10
                     THEN 441+((i-:n/10-1)::bigint*(:n/10-440)/(:n*8/10)) ELSE i END parent
              FROM generate_series(CAST(:start AS integer),CAST(:stop AS integer)) i
            ) fixture
            JOIN asset_type t ON t.code=kind
            JOIN source_system s ON s.id=(parent-1)%40+1
            CROSS JOIN LATERAL generate_series(1,
              CASE WHEN i%10<6 THEN 4 WHEN i%10<9 THEN 24 ELSE 64 END) j
            GROUP BY i,kind,s.id,s.data_domain_id,t.id"""
    )
    connection.execute(
        statement,
        # Batches bound transport/seed statement time; no whole catalogue is built in Python.
        {"n": count, "version": SEED_VERSION, "start": 1, "stop": min(count, 10000)},
    )
    for start in range(10001, count + 1, 10000):
        # Reuse the exact server-side fixture expression rather than retaining a million ORM objects.
        connection.execute(
            statement,
            {
                "n": count,
                "version": SEED_VERSION,
                "start": start,
                "stop": min(count, start + 9999),
            },
        )
    contains = text(
        """INSERT INTO asset_relationship(relationship_type_id,source_asset_id,target_asset_id)
            SELECT r.id,
              CASE WHEN i<=440 THEN (i-1)%40+1
                   WHEN i<=:n/10 THEN 41+(i-1)%400
                   ELSE 441+((i-:n/10-1)::bigint*(:n/10-440)/(:n*8/10)) END,i
            FROM generate_series(CAST(:start AS integer),CAST(:stop AS integer)) i
            JOIN asset_relationship_type r ON r.code='contains'"""
    )
    for start in range(41, count * 9 // 10 + 1, 5000):
        connection.execute(
            contains,
            {"n": count, "start": start, "stop": min(count * 9 // 10, start + 4999)},
        )
    connection.execute(
        text(
            """INSERT INTO asset_relationship(relationship_type_id,source_asset_id,target_asset_id)
            SELECT r.id,i,i+8 FROM generate_series(441,:n/10-8) i
            JOIN asset_relationship_type r ON r.code='data_flow' WHERE i%10=1"""
        ),
        {"n": count},
    )
    # Seed statistics are deliberate fixture preparation, not maintenance of shared application data.
    for table in ("asset", "asset_relationship", "source_system", "domain"):
        connection.execute(text(f"ANALYZE {table}"))


def population(connection: Connection) -> dict[str, JsonValue]:
    """Record exact physical, metadata and status distributions in the fixture receipt."""
    return cast(
        dict[str, JsonValue],
        {
            "assets": connection.scalar(text("SELECT count(*) FROM asset")),
            "relationships": connection.scalar(
                text("SELECT count(*) FROM asset_relationship")
            ),
            "sources": connection.scalar(text("SELECT count(*) FROM source_system")),
            "domains": connection.scalar(text("SELECT count(*) FROM domain")),
            "types": dict(
                connection.execute(
                    text(
                        "SELECT t.code,count(*) FROM asset a JOIN asset_type t ON t.id=a.asset_type_id GROUP BY t.code"
                    )
                ).all()
            ),
            "statuses": dict(
                connection.execute(
                    text("SELECT status::text,count(*) FROM asset GROUP BY status")
                ).all()
            ),
            "origins": dict(
                connection.execute(
                    text("SELECT origin::text,count(*) FROM asset GROUP BY origin")
                ).all()
            ),
            "source_counts": {
                str(row[0]): row[1]
                for row in connection.execute(
                    text(
                        "SELECT source_system_id,count(*) FROM asset GROUP BY source_system_id"
                    )
                )
            },
            "ineligible": connection.scalar(
                text("SELECT count(*) FROM asset WHERE NOT scan_eligible")
            ),
            "widths": list(
                connection.execute(
                    text(
                        "SELECT min(pg_column_size(metadata_json)),avg(pg_column_size(metadata_json)),"
                        "max(pg_column_size(metadata_json)),avg(octet_length(description)) FROM asset"
                    )
                ).one()
            ),
            "database_bytes": connection.scalar(
                text("SELECT pg_database_size(current_database())")
            ),
            "indexes": [
                list(row)
                for row in connection.execute(
                    text(
                        "SELECT indexrelid::regclass::text,pg_relation_size(indexrelid),pg_get_indexdef(indexrelid)"
                        " FROM pg_index WHERE indrelid='asset'::regclass ORDER BY 1"
                    )
                )
            ],
        },
    )


@dataclass(frozen=True)
class Workload:
    """Hold a stable HTTP filter/page and its provisional latency classification."""

    name: str
    params: dict[str, str | int]
    expensive: bool = False


def workloads(count: int) -> list[Workload]:
    """Include difficult broad/deep searches rather than selecting only successful pages."""
    return [
        Workload("unfiltered", {}),
        Workload("shallow", {"offset": 100, "limit": 100}),
        Workload("deep", {"offset": count * 9 // 10}, True),
        Workload("source", {"source_system_ids": 1}),
        Workload("status", {"statuses": "missing"}),
        Workload("source-type", {"source_types": "postgresql"}),
        Workload("rare", {"search": "capacity-needle-314159"}),
        Workload("substring", {"search": "customer"}, True),
        Workload("substring-deep", {"search": "customer", "offset": count // 20}, True),
        Workload("empty", {"search": "never-present-zqxw"}),
        Workload("escaping", {"search": "literal_100%/"}),
        Workload("collation", {"search": "cafe_asset_marker"}),
        Workload("short-substring", {"search": "id"}, True),
        Workload("short-empty", {"search": "zx"}, True),
    ]


@dataclass
class Sample:
    """Retain errors as measurements; a failed request never becomes a passing latency receipt."""

    latency_ms: float = 0
    status: int = 0
    total: int | None = None
    ids: list[int] = field(default_factory=list)
    digest: str = ""
    sql: list[dict[str, JsonValue]] = field(default_factory=list)
    checkout_ms: list[float] = field(default_factory=list)
    error: str | None = None


def percentile(values: list[float], fraction: float) -> float:
    """Use nearest-rank percentiles with explicit sample counts, without interpolation claims."""
    if not values:
        raise ValueError("Cannot summarize an empty workload")
    return sorted(values)[math.ceil(len(values) * fraction) - 1]


class Telemetry:
    """Measure actual router SQL and pool acquisition, without changing application sessions."""

    def __init__(self, configured: Engine) -> None:
        self.engine = configured
        self.active = self.peak = 0
        self.lock = threading.Lock()
        self.acquire = configured.pool.connect

    def __enter__(self) -> Telemetry:
        # QueuePool.connect timing includes waits, creation and pre-ping; report that boundary explicitly.
        def acquire():
            started = time.perf_counter()
            try:
                return self.acquire()
            finally:
                current = _sample.get()
                if current is not None:
                    current.checkout_ms.append((time.perf_counter() - started) * 1000)

        self.engine.pool.connect = acquire
        for name in (
            "before_cursor_execute",
            "after_cursor_execute",
            "handle_error",
            "checkout",
            "checkin",
        ):
            event.listen(self.engine, name, getattr(self, name))
        event.listen(self.engine, "engine_disposed", self.engine_disposed)
        return self

    def __exit__(self, *_args: object) -> None:
        self.engine.pool.connect = self.acquire
        for name in (
            "before_cursor_execute",
            "after_cursor_execute",
            "handle_error",
            "checkout",
            "checkin",
        ):
            event.remove(self.engine, name, getattr(self, name))
        event.remove(self.engine, "engine_disposed", self.engine_disposed)

    def engine_disposed(self, configured: Engine) -> None:
        # Cold-pool trials acquire from the recreated pool, never resurrect disposed sockets.
        self.acquire = configured.pool.connect

        def acquire():
            started = time.perf_counter()
            try:
                return self.acquire()
            finally:
                current = _sample.get()
                if current is not None:
                    current.checkout_ms.append((time.perf_counter() - started) * 1000)

        configured.pool.connect = acquire

    def checkout(self, *_args: object) -> None:
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)

    def checkin(self, *_args: object) -> None:
        with self.lock:
            self.active -= 1

    def before_cursor_execute(
        self, _conn, _cursor, statement, parameters, context, _many
    ):
        current = _sample.get()
        if current is not None:
            record: dict[str, JsonValue] = {
                "statement": statement,
                "parameters": cast(JsonValue, dict(parameters)),
                "started": time.perf_counter(),
            }
            current.sql.append(record)
            context._capacity_record = record

    def after_cursor_execute(
        self, _conn, _cursor, _statement, _parameters, context, _many
    ):
        record = getattr(context, "_capacity_record", None)
        if record is not None:
            record["ms"] = (time.perf_counter() - record.pop("started")) * 1000

    def handle_error(self, context):
        self.after_cursor_execute(
            None, None, None, None, context.execution_context, None
        )
        current = _sample.get()
        if current is not None:
            current.error = str(
                getattr(
                    context.original_exception,
                    "sqlstate",
                    type(context.original_exception).__name__,
                )
            )


def linux_resources() -> dict[str, int]:
    """Sample only this application and its owned PostgreSQL processes, not other users' workloads."""
    result = {}
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith(("VmRSS:", "VmHWM:")):
            key, value, _unit = line.split()
            result[key.rstrip(":") + "_kb"] = int(value)
    values = Path("/proc/self/stat").read_text().rpartition(")")[2].split()
    result["application_cpu_ticks"] = int(values[11]) + int(values[12])
    return result


class ResourceSampler:
    """Sample application and owned PostgreSQL RSS/CPU, including peaks between completed requests."""

    def __init__(self, pid: int | None) -> None:
        self.pid = pid
        self.stop = threading.Event()
        self.peaks: dict[str, int] = {}
        self.failure: OSError | None = None
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self) -> None:
        try:
            self.sample()
        except OSError as exc:
            # Missing instrumentation must not silently produce a complete passing receipt.
            self.failure = exc

    def sample(self) -> None:
        while not self.stop.is_set():
            current = linux_resources()
            if self.pid:
                children = (
                    Path(f"/proc/{self.pid}/task/{self.pid}/children")
                    .read_text()
                    .split()
                )
                rss = cpu_ticks = reads = writes = 0
                for pid in [str(self.pid), *children]:
                    try:
                        status = Path(f"/proc/{pid}/status").read_text()
                        rss += int(
                            next(
                                line.split()[1]
                                for line in status.splitlines()
                                if line.startswith("VmRSS:")
                            )
                        )
                        values = (
                            Path(f"/proc/{pid}/stat")
                            .read_text()
                            .rpartition(")")[2]
                            .split()
                        )
                        cpu_ticks += int(values[11]) + int(values[12])
                        io = dict(
                            line.split(": ", 1)
                            for line in Path(f"/proc/{pid}/io").read_text().splitlines()
                        )
                        reads += int(io["read_bytes"])
                        writes += int(io["write_bytes"])
                    except FileNotFoundError:
                        # Backends may retire normally; their last sampled cumulative counters stay in the receipt.
                        continue
                current.update(
                    postgres_summed_rss_kb=rss,
                    postgres_cpu_ticks=cpu_ticks,
                    postgres_read_bytes=reads,
                    postgres_write_bytes=writes,
                )
            for key, value in current.items():
                self.peaks[key] = max(self.peaks.get(key, 0), value)
            self.stop.wait(0.05)

    def __enter__(self) -> ResourceSampler:
        if self.pid:
            command = Path(f"/proc/{self.pid}/cmdline").read_bytes()
            if str(OUTPUT / "postgres").encode() not in command:
                raise ValueError(
                    "Resource sampling PID must belong to the explicitly owned F05 PostgreSQL instance"
                )
        self.thread.start()
        return self

    def __exit__(self, *_args: object) -> None:
        self.stop.set()
        self.thread.join()
        if self.failure:
            raise self.failure


def database_resources(connection: Connection) -> dict[str, JsonValue]:
    """Take cumulative counters without flushing caches, resetting statistics or changing global settings."""
    row = connection.execute(
        text(
            "SELECT xact_commit,xact_rollback,blks_read,blks_hit,temp_files,temp_bytes,"
            "blk_read_time,blk_write_time FROM pg_stat_database WHERE datname=current_database()"
        )
    ).one()
    return cast(
        dict[str, JsonValue],
        dict(
            zip(
                (
                    "commits",
                    "rollbacks",
                    "blocks_read",
                    "blocks_hit",
                    "temp_files",
                    "temp_bytes",
                    "read_ms",
                    "write_ms",
                ),
                row,
                strict=True,
            )
        ),
    )


async def authorization_checks(
    client: httpx.AsyncClient, count: int
) -> dict[str, JsonValue]:
    """Prove scaled catalogue reads retain human authority and reject disabled/revoked identities."""
    results: dict[str, JsonValue] = {}
    for label, cookie in (
        ("anonymous", None),
        ("disabled", create_session_token(3)),
        ("revoked", create_session_token(4)),
        ("invalid", "invalid"),
    ):
        client.cookies.clear()
        if cookie:
            client.cookies.set("marketplace_session", cookie)
        response = await client.get("/assets")
        results[label] = response.status_code
        if response.status_code != 401:
            raise AssertionError(
                f"{label} authentication returned {response.status_code}"
            )
    client.cookies.set("marketplace_session", create_session_token(2))
    response = await client.get("/assets", params={"limit": 100})
    assert (
        response.status_code == 200 and response.json()["total"] == count - count // 50
    )
    results["unassigned_guest"] = response.status_code
    response = await client.patch("/assets/1", json={"description": "unauthorized"})
    assert response.status_code == 403
    results["guest_write_denied"] = response.status_code
    return results


def assert_result(workload: Workload, sample: Sample, count: int) -> None:
    """Check independent seed markers and bounds; preserve failed requests as failed measurements."""
    if sample.status != 200:
        return
    expected = {
        "unfiltered": count - count // 50,
        "shallow": count - count // 50,
        "deep": count - count // 50,
        "empty": 0,
        "rare": 1,
        "escaping": 1,
        "collation": 1,
        "status": count // 50,
        "substring": count // 8 - count // 200,
        "substring-deep": count // 8 - count // 200,
        "short-substring": count * 196 // 1000,
        "short-empty": 0,
        **source_totals(count),
    }
    if workload.name in expected:
        assert sample.total == expected[workload.name], (workload.name, sample.total)
    expected_ids = {
        "rare": [count - 1],
        "collation": [count - 2],
        "escaping": [count - 3],
        "empty": [],
    }
    if workload.name in expected_ids:
        assert sample.ids == expected_ids[workload.name], (workload.name, sample.ids)
    assert len(sample.ids) <= int(workload.params.get("limit", 25))
    assert len(sample.ids) == len(set(sample.ids))
    assert all(identifier % 50 for identifier in sample.ids)


@lru_cache(maxsize=2)
def source_totals(count: int) -> dict[str, int]:
    """Independently count known seed ordinals without fetching catalogue rows into Python."""
    one = family = 0
    for ordinal in range(1, count + 1):
        if ordinal % 50 == 0:
            continue
        parent = ordinal
        if count // 10 < ordinal <= count * 9 // 10:
            parent = 441 + (ordinal - count // 10 - 1) * (count // 10 - 440) // (
                count * 8 // 10
            )
        source = (parent - 1) % 40 + 1
        one += int(source == 1)
        family += int((source - 1) % 4 == 0)
    return {"source": one, "source-type": family}


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # The benchmark excludes unrelated providers/workers but never disables the schema compatibility guard.
    require_current_revision()
    yield


async def request(client: httpx.AsyncClient, workload: Workload) -> Sample:
    """Exercise real authentication, sync dependency sessions, validation and response serialization."""
    sample = Sample()
    token = _sample.set(sample)
    started = time.perf_counter()
    try:
        response = await client.get("/assets", params=workload.params)
        sample.status = response.status_code
        if response.status_code == 200:
            body = response.json()
            sample.total = body["total"]
            sample.ids = [item["id"] for item in body["items"]]
            sample.digest = hashlib.sha256(response.content).hexdigest()
    finally:
        sample.latency_ms = (time.perf_counter() - started) * 1000
        _sample.reset(token)
    return sample


def summarize(
    samples: list[Sample], duration: float, expensive: bool
) -> dict[str, JsonValue]:
    """Report percentiles alongside failure counts; never drop slow or failed samples."""
    latencies = [sample.latency_ms for sample in samples]
    acquisition = [value for sample in samples for value in sample.checkout_ms]
    target = TARGETS["expensive_p95_ms" if expensive else "ordinary_p95_ms"]
    statements = [record for sample in samples for record in sample.sql]
    costs = {
        kind: [
            float(cast(float, record.get("ms", 0)))
            for record in statements
            if "FROM asset" in str(record["statement"])
            and ("count(" in str(record["statement"]).lower()) == (kind == "count")
        ]
        for kind in ("count", "page")
    }
    return {
        "samples": len(samples),
        "seconds": duration,
        "requests_per_second": len(samples) / duration,
        "p50_ms": percentile(latencies, 0.5),
        "p95_ms": percentile(latencies, 0.95),
        "target_p95_ms": target,
        "errors": sum(sample.status != 200 for sample in samples),
        "sql_timeouts": sum(sample.error == "57014" for sample in samples),
        "pool_acquisition_p95_ms": percentile(acquisition, 0.95)
        if acquisition
        else None,
        "sql_queries_min": min(len(sample.sql) for sample in samples),
        "sql_queries_max": max(len(sample.sql) for sample in samples),
        "cost_p95_ms": {
            kind: percentile(values, 0.95) if values else None
            for kind, values in costs.items()
        },
        "passed": all(
            sample.status == 200 and sample.error is None for sample in samples
        )
        and percentile(latencies, 0.95) <= target
        and all(
            float(cast(float, record.get("ms", 0))) < 5000 for record in statements
        ),
    }


def plans(connection: Connection, samples: list[Sample], destination: Path) -> None:
    """Explain the exact captured Asset count/page SQL with the unchanged execution budget."""
    seen: set[str] = set()
    for sample in samples:
        for record in sample.sql:
            statement = str(record["statement"])
            if "FROM asset" not in statement or statement in seen:
                continue
            seen.add(statement)
            # A timeout remains visible in its own plan receipt; no larger diagnostic timeout is used.
            from sqlalchemy.exc import DBAPIError

            estimated = None
            try:
                with connection.begin_nested():
                    estimated = connection.exec_driver_sql(
                        "EXPLAIN (FORMAT JSON) " + statement,
                        cast(dict, record["parameters"]),
                    ).scalar_one()
                    value = connection.exec_driver_sql(
                        "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + statement,
                        cast(dict, record["parameters"]),
                    ).scalar_one()
                    memory = connection.scalar(text("SHOW work_mem"))
                write_json(
                    destination / f"{len(seen)}.json",
                    {
                        "sql": record,
                        "estimated": estimated,
                        "work_mem": memory,
                        "plan": value,
                    },
                )
            except DBAPIError as exc:
                write_json(
                    destination / f"{len(seen)}.json",
                    {
                        "sql": record,
                        "estimated": estimated,
                        "error": getattr(exc.orig, "sqlstate", type(exc.orig).__name__),
                    },
                )


async def measure(count: int, args: argparse.Namespace) -> dict[str, JsonValue]:
    """Use bounded closed-loop concurrency and retain every raw request sample."""
    app = FastAPI(lifespan=lifespan)
    app.include_router(router)
    available = workloads(count)
    requested = set(args.workloads or [])
    unknown = requested - {item.name for item in available}
    if unknown:
        raise ValueError(f"Unknown workloads: {', '.join(sorted(unknown))}")
    selected = [item for item in available if not requested or item.name in requested]
    result: dict[str, JsonValue] = {}
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with (
        lifespan(app),
        httpx.AsyncClient(
            transport=transport,
            base_url="http://capacity.local",
            cookies={"marketplace_session": create_session_token(2)},
        ) as client,
    ):
        if args.condition != "buffers-cold":
            result["authorization"] = await authorization_checks(client, count)
        with (
            Telemetry(engine) as telemetry,
            ResourceSampler(args.postgres_pid) as resources,
        ):
            for workload in selected:
                for _ in range(args.warmups):
                    await request(client, workload)
                with engine.connect() as connection:
                    before = database_resources(connection)
                started = time.perf_counter()
                samples: list[Sample] = []
                for batch in range(0, args.samples, args.concurrency):
                    if args.condition == "pool-cold":
                        engine.dispose()
                    samples.extend(
                        await asyncio.gather(
                            *(
                                request(client, workload)
                                for _ in range(
                                    min(args.concurrency, args.samples - batch)
                                )
                            )
                        )
                    )
                duration = time.perf_counter() - started
                for sample in samples:
                    assert_result(workload, sample, count)
                destination = OUTPUT / args.run / workload.name
                write_json(
                    destination / "samples.json", [asdict(item) for item in samples]
                )
                result[workload.name] = summarize(samples, duration, workload.expensive)
                with engine.connect() as connection:
                    after = database_resources(connection)
                    cast(dict, result[workload.name])["database_delta"] = {
                        key: cast(float, after[key]) - cast(float, before[key])
                        for key in before
                    }
                    with Session(connection) as session:
                        if workload.params.get("search"):
                            with _inventory_search_memory(session):
                                plans(connection, samples, destination / "plans")
                        else:
                            plans(connection, samples, destination / "plans")
                write_json(OUTPUT / args.run / "summary.json", result)
            result["resources"] = {
                **linux_resources(),
                **resources.peaks,
                "peak_checkouts": telemetry.peak,
                "remaining_checkouts": telemetry.active,
            }
            if telemetry.active:
                raise AssertionError(
                    "Request sessions have not returned their checkouts"
                )
    return result


def main() -> int:
    """Separate seed preparation from measurements; refuse overwriting an existing run."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--run", default="baseline")
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument("--warmups", type=int, default=3)
    parser.add_argument(
        "--condition", choices=("warm", "pool-cold", "buffers-cold"), default="warm"
    )
    parser.add_argument("--workloads", nargs="+")
    parser.add_argument("--postgres-pid", type=int)
    parser.add_argument("--population-record", type=Path)
    args = parser.parse_args()
    if args.samples < 1 or not 1 <= args.concurrency <= 10 or args.warmups < 0:
        parser.error(
            "Positive samples, concurrency 1..10 and non-negative warmups required"
        )
    if Path(args.run).name != args.run or (OUTPUT / args.run).exists():
        parser.error(
            "Use a new single-component run name; prior evidence is never overwritten"
        )
    if args.condition == "buffers-cold" and (
        args.samples != 1
        or args.warmups != 0
        or not args.workloads
        or len(args.workloads) != 1
        or args.population_record is None
    ):
        parser.error(
            "Shared-buffer-cold probes need one sample/workload, zero warmups and a verified population record; restart only the owned instance before each probe"
        )
    with engine.begin() as connection:
        identity = guard(connection)
        if args.seed is not None:
            write_json(OUTPUT / f"{identity['database']}-targets.json", TARGETS)
            seed_population(connection, args.seed)
        if args.population_record:
            recorded = json.loads(args.population_record.read_text())
            if (
                recorded["identity"]["database"] != identity["database"]
                or args.seed is not None
            ):
                parser.error(
                    "Population record must name this exact database and cannot be used for seeding"
                )
            counts = recorded["counts"]
        else:
            counts = population(connection)
    write_json(
        OUTPUT / args.run / "configuration.json",
        {
            "seed_version": SEED_VERSION,
            "identity": identity,
            "counts": counts,
            "arguments": vars(args),
            "workloads": [
                asdict(item) for item in workloads(cast(int, counts["assets"]))
            ],
            "targets": TARGETS,
            "percentile_method": "nearest-rank, including failed requests",
            "qualification_samples": args.samples >= 100,
            "cpu_count": os.cpu_count(),
            "cache_condition": args.condition + "; OS page cache not flushed",
            "pool": database_settings().model_dump(),
            "versions": {
                name: importlib.metadata.version(name)
                for name in (
                    "fastapi",
                    "starlette",
                    "pydantic",
                    "sqlalchemy",
                    "psycopg",
                )
            },
            "source_sha256": {
                str(path.relative_to(ROOT)): hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
                for path in (
                    Path(__file__),
                    ROOT / "server/app/assets/service.py",
                    ROOT / "server/uv.lock",
                )
            },
        },
    )
    if args.seed is not None:
        print("Seeded exact Asset population:", counts["assets"])
        return 0
    result = asyncio.run(measure(cast(int, counts["assets"]), args))
    write_json(OUTPUT / args.run / "summary.json", result)
    print(json.dumps(result, indent=2))
    engine.dispose()
    return (
        0
        if all(
            cast(dict, value).get("passed", True)
            for key, value in result.items()
            if key not in {"resources", "authorization"}
        )
        and cast(dict, result["resources"]).get("VmHWM_kb", 0)
        <= TARGETS["application_peak_rss_kb"]
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
