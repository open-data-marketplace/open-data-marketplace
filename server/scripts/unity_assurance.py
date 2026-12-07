"""Bounded exact-state evidence over one exported PostgreSQL snapshot."""

import gzip
import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from sqlalchemy import Engine, text

from scripts.scan_harness import write_once


@dataclass(frozen=True)
class Evidence:
    # Only reviewed table/projection definitions may become SQL; CLI inputs remain bound values.
    table: str
    projection: str
    predicate: str = "true"
    encoding: Literal[
        "text", "asset_clock", "inventory_clock", "product_clock", "claim", "withheld"
    ] = "text"
    joins: str = ""


SOURCE = "t.source_system_id=:source"
SPECS = {
    "asset_semantic_clocks": Evidence(
        "asset", "jsonb_build_array(t.id,t.updated_at)::text", SOURCE
    ),
    "assets": Evidence(
        "asset",
        "(to_jsonb(t)-'last_seen_at'-'assignment_resolved_at'-'updated_at')::text",
        SOURCE,
    ),
    "inventory": Evidence(
        "source_discovered_container",
        "(to_jsonb(t)-'last_seen_at'-'updated_at'-'discovery_run_id')::text",
        SOURCE,
    ),
    "attributes": Evidence(
        "asset_attribute_value",
        "to_jsonb(t)::text",
        "EXISTS(SELECT 1 FROM asset a WHERE a.id=t.asset_id AND a.source_system_id=:source)",
    ),
    "relationships": Evidence(
        "asset_relationship",
        "to_jsonb(t)::text",
        "EXISTS(SELECT 1 FROM asset a WHERE a.id IN (t.source_asset_id,t.target_asset_id) AND a.source_system_id=:source)",
    ),
    "releases": Evidence("data_product_release", "to_jsonb(t)::text"),
    "products": Evidence(
        "data_product", "(to_jsonb(t)-'updated_at'-'compatibility_checked_at')::text"
    ),
    "operational_assets": Evidence(
        "asset",
        "t.id,t.last_seen_at,t.assignment_resolved_at,EXISTS(SELECT 1 FROM source_staged_change c WHERE c.run_id+0=:run AND c.epoch=:epoch AND c.applied_asset_id=t.id AND c.category NOT IN ('conflicting','withheld'))",
        SOURCE,
        "asset_clock",
    ),
    "operational_inventory": Evidence(
        "source_discovered_container",
        "t.id,t.last_seen_at,t.updated_at,t.discovery_run_id",
        SOURCE,
        "inventory_clock",
    ),
    "operational_products": Evidence(
        "data_product",
        "t.id,t.updated_at,t.compatibility_checked_at",
        encoding="product_clock",
    ),
    "claims": Evidence(
        "source_staged_change",
        "t.resolved_identity,t.locator,t.matched_asset_id,t.category,t.reason,t.fingerprint_version,t.source_fingerprint",
        "t.run_id=:run AND t.epoch=:epoch",
        "claim",
    ),
    "withheld": Evidence(
        "source_staged_change",
        "t.locator,t.reason,t.facts->'selected_scope_held',o.provider_identity,o.object_type,o.parent_locator,o.parent_identity,o.payload_hash",
        "t.run_id=:run AND t.epoch=:epoch AND t.category='withheld'",
        "withheld",
        "JOIN source_staged_observation o ON o.id=t.observation_id",
    ),
}


def sql_for(spec: Evidence) -> str:
    # Select a bounded global ID window before source filtering or wide JSON projection, including sparse tails.
    return f"""WITH chosen AS MATERIALIZED (
        SELECT id FROM {spec.table} WHERE id>:cursor ORDER BY id LIMIT :limit
    ) SELECT t.id,{spec.projection} FROM chosen JOIN {spec.table} t ON t.id=chosen.id {spec.joins}
      WHERE {spec.predicate} ORDER BY t.id"""


@contextmanager
def pinned_snapshot(engine: Engine) -> Iterator[str]:
    # A keeper permits reader-process recovery against exactly the same immutable MVCC input.
    with (
        engine.connect().execution_options(isolation_level="REPEATABLE READ") as keeper,
        keeper.begin(),
    ):
        keeper.execute(text("SET TRANSACTION READ ONLY"))
        yield str(keeper.scalar(text("SELECT pg_export_snapshot()")))


def line_for(row: Sequence[object], encoding: str) -> str:
    # Preserve the accepted benchmark's exact normalization and separate operational clock contract.
    if encoding == "text":
        return str(row[1]) + "\n"
    values = list(row[1:])
    if encoding in {"claim", "withheld"}:
        return json.dumps(values, default=str, separators=(",", ":")) + "\n"
    if encoding == "inventory_clock":
        values = [
            "inventory:" + str(values[0]),
            values[1],
            values[2],
            "inventory",
            values[3],
        ]
    elif encoding == "product_clock":
        values = ["product:" + str(values[0]), values[1], values[2], "compatibility"]
    return json.dumps(values, default=str) + "\n"


def digest_file(path: Path) -> dict[str, int | str]:
    # Verify every resumed chunk's plaintext, not just its compressed file size or row count.
    checksum, count = hashlib.sha256(), 0
    with gzip.open(path, "rb") as stream:
        for line in stream:
            checksum.update(line)
            count += 1
    return {"rows": count, "sha256": checksum.hexdigest()}


def capture_table(
    engine: Engine,
    output: Path,
    name: str,
    snapshot: str,
    *,
    source: int,
    run: int,
    epoch: int,
    batch: int = 500,
) -> dict[str, int | str]:
    # Receipts resume only while the keeper's exact snapshot remains importable; a lost keeper fails closed.
    if name not in SPECS or not 1 <= batch <= 1000:
        raise ValueError("Unknown evidence stream or unbounded batch")
    spec = SPECS[name]
    folder = output / name
    folder.mkdir(parents=True, exist_ok=True)
    identity = {
        "algorithm": 1,
        "snapshot": snapshot,
        "source": source,
        "run": run,
        "epoch": epoch,
        "batch": batch,
        "query": sql_for(spec),
    }
    identity_path = folder / "input.json"
    if identity_path.exists():
        if json.loads(identity_path.read_text()) != identity:
            raise ValueError(
                "Evidence input changed; retain it and start a new assurance attempt"
            )
    else:
        write_once(identity_path, identity)
    checksum, count, cursor, sequence = hashlib.sha256(), 0, 0, 0
    # Validate the imported snapshot even when all chunks were written before an acknowledgement was lost.
    with (
        engine.connect().execution_options(isolation_level="REPEATABLE READ") as db,
        db.begin(),
    ):
        db.execute(text("SET TRANSACTION READ ONLY"))
        # PostgreSQL requires import before the first SELECT; this server-generated grammar excludes SQL text.
        if re.fullmatch(r"[0-9A-Fa-f]+-[0-9A-Fa-f]+-[0-9]+", snapshot) is None:
            raise ValueError("Invalid PostgreSQL snapshot identifier")
        db.exec_driver_sql("SET TRANSACTION SNAPSHOT '" + snapshot + "'")
        while True:
            receipt_path = folder / f"{sequence:08}.json"
            chunk = folder / f"{sequence:08}.jsonl.gz"
            if receipt_path.exists():
                receipt = json.loads(receipt_path.read_text())
                if (
                    receipt["lower"] != cursor
                    or digest_file(chunk) != receipt["digest"]
                ):
                    raise ValueError("Evidence receipt or chunk changed")
            else:
                args = {
                    "source": source,
                    "run": run,
                    "epoch": epoch,
                    "cursor": cursor,
                    "limit": batch,
                }
                # IDs, not selected matching rows, advance the cursor through sparse source populations.
                ids = db.scalars(
                    text(
                        f"SELECT id FROM {spec.table} WHERE id>:cursor ORDER BY id LIMIT :limit"
                    ),
                    args,
                ).all()
                rows = db.execute(text(sql_for(spec)), args).all() if ids else []
                temporary = folder / f"{sequence:08}.pending.gz"
                with gzip.open(temporary, "wt") as stream:
                    for row in rows:
                        stream.write(line_for(row, spec.encoding))
                # A crash before the receipt may replay this same immutable unit; committed receipts are never overwritten.
                temporary.replace(chunk)
                receipt = {
                    "lower": cursor,
                    "upper": ids[-1] if ids else cursor,
                    "done": not ids,
                    "digest": digest_file(chunk),
                }
                write_once(receipt_path, receipt)
            with gzip.open(chunk, "rb") as stream:
                for line in stream:
                    checksum.update(line)
                    count += 1
            cursor = receipt["upper"]
            if receipt["done"]:
                return {"rows": count, "sha256": checksum.hexdigest()}
            sequence += 1


def capture(
    engine: Engine, source: int, output: Path, snapshot: str, *, run: int, epoch: int
) -> dict[str, dict[str, int | str]]:
    # Content, governance, history, semantic clocks and observation clocks remain distinct exact streams.
    result = {
        name: capture_table(
            engine, output, name, snapshot, source=source, run=run, epoch=epoch
        )
        for name in SPECS
    }
    target = output / "manifest.json"
    if target.exists():
        if json.loads(target.read_text()) != result:
            raise ValueError("Completed evidence changed")
    else:
        write_once(target, result)
    return result


def operational_file(output: Path, target: Path) -> None:
    # Reuse the established operational-clock validator without materializing its millions of rows in memory.
    with gzip.open(target, "wb") as destination:
        for name in (
            "operational_assets",
            "operational_inventory",
            "operational_products",
        ):
            for chunk in sorted((output / name).glob("*.jsonl.gz")):
                with gzip.open(chunk, "rb") as source:
                    for line in source:
                        destination.write(line)


def claims_digest(output: Path) -> dict[str, int | str]:
    # Preserve semantic-claims-v2's exact C-order checksum using bounded disk sorting, not a database-wide sort.
    checksum, count = hashlib.sha256(), 0
    with tempfile.TemporaryDirectory(dir=output, prefix="claim-sort-") as temporary:
        raw, ordered = Path(temporary) / "raw", Path(temporary) / "ordered"
        with raw.open("w") as stream:
            for chunk in sorted((output / "claims").glob("*.jsonl.gz")):
                with gzip.open(chunk, "rt") as source:
                    for line in source:
                        values = json.loads(line)
                        parts = [
                            "0"
                            if value is None
                            else "1"
                            + (
                                f"{value:020d}"
                                if isinstance(value, int)
                                else str(value).encode().hex()
                            )
                            for value in values
                        ]
                        stream.write("\t".join(parts) + "\t" + line)
                        count += 1
        subprocess.run(
            ["sort", "-S", "32M", "-o", str(ordered), str(raw)],
            env={**os.environ, "LC_ALL": "C"},
            check=True,
        )
        with ordered.open() as stream:
            for line in stream:
                checksum.update(line.rstrip("\n").rsplit("\t", 1)[1].encode())
    return {
        "specification": "semantic-claims-v2",
        "rows": count,
        "sha256": checksum.hexdigest(),
    }


def withheld_digest(output: Path) -> dict[str, int | str]:
    # This fixed fixture has a small structural withheld set; unexpected growth fails explicitly rather than consuming unbounded memory.
    rows = []
    for chunk in sorted((output / "withheld").glob("*.jsonl.gz")):
        with gzip.open(chunk, "rt") as stream:
            for line in stream:
                rows.append(json.loads(line))
                if len(rows) > 10_000:
                    raise ValueError("Withheld assurance budget exceeded")
    checksum = hashlib.sha256()
    for row in sorted(rows, key=lambda value: value[0].encode()):
        checksum.update((json.dumps(row, separators=(",", ":")) + "\n").encode())
    return {"count": len(rows), "sha256": checksum.hexdigest()}
