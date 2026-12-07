"""Read-only exact provider verification against the retained final ten-replica REST snapshots."""

import gzip
import hashlib
import json
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from scripts.scan_harness import write_once

BASE = "http://localhost:8081/api/2.1/unity-catalog"


def canonical(value: object) -> str:
    # Full source-owned payloads include native identities, field availability and ordered columns.
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
    ).hexdigest()


class Provider:
    def __init__(self, rate: float = 25) -> None:
        # Assurance reads never increase the local source's accepted request-start ceiling.
        if not 0 < rate <= 25:
            raise ValueError("Unsupported assurance rate")
        self.interval, self.next_start = 1 / rate, 0.0
        self.requests = self.response_bytes = 0

    def listing(self, kind: str, **parameters):
        # Continuations remain sequential; empty pages and token cycles cannot imply completeness.
        names, tokens = set(), set()
        while True:
            if self.requests >= 200_000:
                raise ValueError("Provider verification request budget exceeded")
            time.sleep(max(0, self.next_start - time.monotonic()))
            self.next_start = time.monotonic() + self.interval
            with urlopen(
                BASE + "/" + kind + "?" + urlencode(parameters), timeout=30
            ) as response:
                payload = response.read(32 * 1024**2 + 1)
            self.requests += 1
            self.response_bytes += len(payload)
            if len(payload) > 32 * 1024**2:
                raise ValueError("Provider response budget exceeded")
            document = json.loads(payload)
            for row in document.get(kind, []):
                if row["name"] in names:
                    raise ValueError("Duplicate provider locator")
                names.add(row["name"])
                if len(names) > 100_000:
                    raise ValueError("Provider population verification budget exceeded")
                yield row
            token = document.get("next_page_token")
            if not token:
                return
            if token in tokens:
                raise ValueError("Provider continuation cycle")
            tokens.add(token)
            parameters["page_token"] = token


def verify(reference: Path, output: Path) -> dict:
    # Reuse authoritative accepted snapshots; never regenerate or adjust business schema plans.
    provider = Provider()
    if any(
        not (
            reference
            / "inventories"
            / f"final-idempotency-repeat-replica{index:02}-full-source.json.gz"
        ).is_file()
        for index in range(1, 11)
    ):
        raise ValueError("Complete authoritative replica snapshots are required")
    roots = list(provider.listing("catalogs", max_results=1000))
    counts: Counter[str] = Counter()
    replicas = []
    for index in range(1, 11):
        suffix = f"_scale{index:02}"
        path = (
            reference
            / "inventories"
            / f"final-idempotency-repeat-replica{index:02}-full-source.json.gz"
        )
        with gzip.open(path, "rt") as stream:
            payload = stream.read(128 * 1024**2 + 1)
        if len(payload) > 128 * 1024**2:
            raise ValueError("Replica reference memory budget exceeded")
        expected_rows = json.loads(payload)
        expected = {
            (row["kind"], row["qualified_name"]): canonical(row["metadata"])
            for row in expected_rows
        }
        if len(expected) != len(expected_rows):
            raise ValueError("Duplicate reference identities")
        observed = {}

        def record(
            kind: str, name: str, payload: dict, observed: dict = observed
        ) -> None:
            # Hash every exact payload, rather than proving equality only through total counts.
            key = (kind, name)
            if key in observed:
                raise ValueError("Duplicate observed identity")
            observed[key] = canonical(payload)
            counts[kind] += 1
            if kind == "table":
                counts["column"] += len(payload.get("columns", []))

        for catalog in roots:
            if not catalog["name"].endswith(suffix):
                continue
            name = catalog["name"]
            record("catalog", name, catalog)
            for schema in provider.listing(
                "schemas", catalog_name=name, max_results=1000
            ):
                namespace = name + "." + schema["name"]
                record("schema", namespace, schema)
                for table in provider.listing(
                    "tables",
                    catalog_name=name,
                    schema_name=schema["name"],
                    max_results=50,
                ):
                    record("table", namespace + "." + table["name"], table)
        differences = [
            list(key)
            for key in expected.keys() | observed.keys()
            if expected.get(key) != observed.get(key)
        ]
        result = {
            "replica": index,
            "passed": not differences,
            "objects": len(observed),
            "expected_digest": canonical(
                sorted((list(key), value) for key, value in expected.items())
            ),
            "observed_digest": canonical(
                sorted((list(key), value) for key, value in observed.items())
            ),
            "differences": sorted(differences),
        }
        write_once(output / f"replica-{index:02}.json", result)
        if differences:
            raise ValueError(
                "Provider state differs from accepted manifest; evidence retained"
            )
        replicas.append(result)
    after = list(provider.listing("catalogs", max_results=1000))
    roots_equal = canonical(sorted(roots, key=lambda row: row["name"])) == canonical(
        sorted(after, key=lambda row: row["name"])
    )
    if not roots_equal:
        raise ValueError("Catalog roots changed during provider verification")
    result = {
        "passed": True,
        "counts": dict(counts),
        "managed_objects": sum(counts.values()),
        "replicas": replicas,
        "root_descriptors_stable": roots_equal,
        "requests": provider.requests,
        "response_bytes": provider.response_bytes,
        "rate_ceiling": 25,
        "reference": str(reference),
        "mutation": False,
    }
    write_once(output / "provider-state.json", result)
    return result
