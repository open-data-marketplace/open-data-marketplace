"""Seed ordinary Unity Catalog tags on existing Databricks demo assets."""

import argparse
import hashlib
import itertools
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import local
from urllib.parse import quote, urlsplit

import requests

UC = "/api/2.1/unity-catalog"
TAG_API = f"{UC}/entity-tag-assignments"
DOMAINS = dict(
    zip(
        (
            "customer_data",
            "claims_data",
            "banking_data",
            "finance_ledger",
            "compliance_data",
            "risk_analytics",
            "operations_data",
            "workforce_data",
            "marketing_data",
            "technology_operations",
        ),
        (
            "customer",
            "insurance",
            "banking",
            "finance",
            "compliance",
            "risk",
            "operations",
            "workforce",
            "marketing",
            "it",
        ),
        strict=True,
    )
)
CATALOGS = {f"{prefix}_portfolio01": domain for prefix, domain in DOMAINS.items()}
COUNTS = {
    "catalog": 5,
    "schema": 15,
    "table": 50,
    "view": 10,
    "column": 100,
    "volume": 15,
}
OWNERS = {
    "customer": "customer_management",
    "insurance": "claims_operations",
    "banking": "banking_operations",
    "finance": "finance",
    "compliance": "compliance",
    "risk": "risk_management",
    "operations": "operations",
    "workforce": "people_operations",
    "marketing": "marketing",
    "it": "it_operations",
}
PII = re.compile(
    r"(?:^|_)(email|phone|first_name|last_name|full_name|birth_date|date_of_birth|ssn|address|postal_code)(?:_|$)"
)
SAFE_NAME = re.compile(r"[A-Za-z0-9_]+")


class ApiError(Exception):
    def __init__(self, method, path, status, code):
        super().__init__(f"{method} {path}: HTTP {status} {code}")
        self.status = status


class Databricks:
    def __init__(self, host, token):
        url = urlsplit(host)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.path
            or url.query
            or url.fragment
            or url.username
        ):
            raise ValueError("DATABRICKS_HOST must be an HTTPS workspace origin")
        self.host = host
        self.token = token
        self.sessions = local()

    def call(self, method, path, **kwargs):
        if not hasattr(self.sessions, "http"):
            self.sessions.http = requests.Session()
            self.sessions.http.headers["Authorization"] = f"Bearer {self.token}"
        for attempt in range(5):
            try:
                response = self.sessions.http.request(
                    method,
                    self.host + path,
                    timeout=(10, 30),
                    allow_redirects=False,
                    **kwargs,
                )
            except (requests.Timeout, requests.ConnectionError):
                if method != "GET" or attempt == 4:
                    raise ApiError(
                        method, path, 0, "transport outcome uncertain"
                    ) from None
                time.sleep(0.5 * 2**attempt)
                continue
            if response.ok and response.status_code < 300:
                return response.json() if response.content else {}
            if attempt < 4 and (
                response.status_code == 429
                or method == "GET"
                and response.status_code in {408, 500, 502, 503, 504}
            ):
                retry = response.headers.get("Retry-After", "")
                time.sleep(
                    min(15, int(retry)) if retry.isdecimal() else 0.5 * 2**attempt
                )
                continue
            try:
                code = response.json().get("error_code", "")
            except ValueError:
                code = ""
            raise ApiError(method, path, response.status_code, code)
        raise AssertionError("request loop exhausted")

    def items(self, path, field, **params):
        cursors = set()
        while True:
            result = self.call("GET", path, params=params)
            yield from result.get(field, [])
            cursor = result.get("next_page_token")
            if not cursor:
                return
            if cursor in cursors:
                raise ValueError(f"Repeated page cursor from {path}")
            cursors.add(cursor)
            params["page_token"] = cursor


@dataclass(frozen=True)
class Asset:
    kind: str
    parts: tuple[str, ...]
    comment: str = ""

    @property
    def name(self):
        return ".".join(self.parts)

    @property
    def domain(self):
        return CATALOGS[self.parts[0]]

    @property
    def api_type(self):
        return "tables" if self.kind == "view" else self.kind + "s"

    @property
    def endpoint(self):
        return f"{TAG_API}/{self.api_type}/{quote(self.name, safe='')}/tags"


def discover(api, catalogs, schemas, workers):
    assets = []
    excluded = Counter()
    scopes = []
    for catalog in api.items(f"{UC}/catalogs", "catalogs", max_results=100):
        name = catalog["name"]
        if name not in catalogs:
            continue
        assets.append(Asset("catalog", (name,), catalog.get("comment") or ""))
        for schema in api.items(
            f"{UC}/schemas", "schemas", catalog_name=name, max_results=100
        ):
            path = (name, schema["name"])
            if schemas and not {path[-1], ".".join(path)}.intersection(schemas):
                continue
            if path[-1] == "information_schema":
                excluded["information_schema"] += 1
            else:
                assets.append(Asset("schema", path, schema.get("comment") or ""))
            scopes.append(path)
    if {a.name for a in assets if a.kind == "catalog"} != catalogs:
        raise ValueError("One or more requested demo catalogs are not visible")

    def contents(path):
        result, views = [], 0
        args = {"catalog_name": path[0], "schema_name": path[1], "max_results": 100}
        for table in api.items(f"{UC}/tables", "tables", **args):
            kind = (
                "view"
                if table["table_type"] in {"VIEW", "MATERIALIZED_VIEW", "METRIC_VIEW"}
                else "table"
            )
            parts = (*path, table["name"])
            if path[1] == "information_schema":
                views += kind == "view"
                continue
            result.append(Asset(kind, parts, table.get("comment") or ""))
            if kind == "table":
                columns = table.get("columns")
                if columns is None:
                    columns = api.call(
                        "GET", f"{UC}/tables/{quote(table['full_name'], safe='')}"
                    )["columns"]
                result.extend(
                    Asset("column", (*parts, col["name"]), col.get("comment") or "")
                    for col in columns
                )
        if path[1] != "information_schema":
            result.extend(
                Asset("volume", (*path, item["name"]), item.get("comment") or "")
                for item in api.items(f"{UC}/volumes", "volumes", **args)
            )
        return result, views

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for objects, views in pool.map(contents, scopes):
            assets.extend(objects)
            excluded["system_views"] += views
    return assets, dict(excluded)


def ranked(assets, seed, preferred=()):
    grouped = defaultdict(list)
    for asset in assets:
        if all(SAFE_NAME.fullmatch(part) for part in asset.parts):
            grouped[asset.domain].append(asset)

    def score(asset):
        digest = hashlib.sha256(f"{seed}:{asset.kind}:{asset.name}".encode()).digest()
        pii_column = asset.kind == "column" and PII.search(asset.parts[-1].lower())
        return (not pii_column, asset.parts not in preferred, digest)

    order = sorted(
        grouped, key=lambda domain: hashlib.sha256(f"{seed}:{domain}".encode()).digest()
    )
    groups = [sorted(grouped[domain], key=score) for domain in order]
    return [
        asset
        for row in itertools.zip_longest(*groups)
        for asset in row
        if asset is not None
    ]


def has_okf(api, volume):
    pending = [volume.parts]
    while pending:
        path = pending.pop()
        endpoint = "/api/2.0/fs/directories/Volumes/" + "/".join(
            quote(part, safe="") for part in path
        )
        files = set()
        for item in api.items(endpoint, "contents", page_size=100):
            name = item["name"]
            if name in {".", ".."} or "/" in name:
                raise ValueError(f"Invalid volume listing entry at {endpoint}")
            if item["is_directory"]:
                pending.append((*path, name))
            else:
                files.add(name)
        if {"index.md", "okf-validation.json"} <= files:
            return True
    return False


def tags(asset, okf):
    layer = (
        {"raw": "bronze", "clean": "silver"}.get(asset.parts[1].split("_")[0])
        if len(asset.parts) > 1
        else None
    )
    if len(asset.parts) > 1 and asset.parts[1].split("_")[0] in {
        "bronze",
        "silver",
        "gold",
    }:
        layer = asset.parts[1].split("_")[0]
    domain = asset.domain
    governed_subject = domain in {
        "finance",
        "banking",
        "insurance",
        "compliance",
        "risk",
    }
    values = {"business_domain": domain, "data_owner": OWNERS[domain]}
    if asset.kind == "catalog":
        return {**values, "data_classification": "internal"}
    if asset.kind == "schema":
        return {
            **values,
            **({"data_layer": layer} if layer else {"data_classification": "internal"}),
        }
    if asset.kind == "volume":
        development = asset.parts[1].startswith("dev_")
        return {
            "business_domain": domain,
            "data_format": "unstructured",
            "data_classification": "confidential" if governed_subject else "internal",
            "criticality": "high" if governed_subject else "medium",
            "ai_readiness": "under_review" if development and okf else "not_assessed",
            **({"knowledge_format": "okf"} if okf else {}),
        }
    if asset.kind == "column":
        if PII.search(asset.parts[-1].lower()):
            return {
                "contains_pii": "true",
                "data_sensitivity": "high",
                "data_classification": "confidential",
            }
        if asset.parts[-1].endswith(("_id", "_code", "_key")):
            return {"data_sensitivity": "medium"}
        return {"data_classification": "internal"}
    subject = asset.parts[-1].lower()
    sensitive = bool(
        re.search(
            r"profile|address|customer|claim|policyholder|employee|payroll", subject
        )
    )
    technical = bool(
        re.search(r"reference|lookup|mapping|code|currency|configuration", subject)
    )
    values = {
        "business_domain": domain,
        "data_format": "structured",
        "data_classification": "confidential" if sensitive else "internal",
        "criticality": "low"
        if technical
        else "high"
        if governed_subject or sensitive
        else "medium",
        "data_quality_status": "monitored"
        if layer in {"silver", "gold"}
        else "pending",
    }
    if layer:
        values["data_layer"] = layer
    if sensitive:
        values["regulatory_scope"] = "gdpr"
    elif domain in {"finance", "compliance"}:
        values.update(
            update_frequency="monthly"
            if "report" in subject or "period" in subject
            else "daily",
            retention_period="7_years",
        )
    else:
        values["certification_status"] = "pending"
    return values


def direct(api, asset):
    return {row["tag_key"]: row for row in api.items(asset.endpoint, "tag_assignments")}


def save(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    temporary.replace(path)


def key_of(row):
    return row["kind"], row["entity_name"], row["tag_key"]


def same_receipt(record, current):
    return current and all(
        current.get(field) == record.get(field)
        for field in ("tag_value", "update_time", "updated_by")
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["dry-run", "apply", "verify-only", "cleanup"])
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--catalog", action="append", choices=CATALOGS)
    parser.add_argument(
        "--schema", action="append", help="Short or catalog-qualified schema name"
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 17))
    parser.add_argument("--confirm-cleanup", action="store_true")
    for kind, count in COUNTS.items():
        parser.add_argument(f"--{kind}-count", type=int, default=count)
    args = parser.parse_args()
    if args.manifest.resolve() == args.report.resolve():
        parser.error("--report and --manifest must use separate files")
    limits = {kind: getattr(args, f"{kind}_count") for kind in COUNTS}
    if any(n < 0 for n in limits.values()):
        parser.error("Counts must be nonnegative")
    if args.mode == "cleanup" and not args.confirm_cleanup:
        parser.error("cleanup requires --confirm-cleanup")
    if args.mode in {"verify-only", "cleanup"} and not args.manifest.is_file():
        parser.error("an existing manifest is required")
    api = Databricks(
        os.environ["DATABRICKS_HOST"].rstrip("/"), os.environ["DATABRICKS_TOKEN"]
    )
    start = time.monotonic()
    report = {"host": api.host, "mode": args.mode, "results": [], "errors": []}
    manifest = (
        json.loads(args.manifest.read_text())
        if args.manifest.exists()
        else {"host": api.host, "created": []}
    )
    if manifest["host"] != api.host:
        parser.error("manifest belongs to a different workspace")
    owned = {key_of(row): row for row in manifest["created"]}

    def verify_or_cleanup(row):
        asset = Asset(row["kind"], tuple(row["entity_name"].split(".")))
        endpoint = f"{asset.endpoint}/{quote(row['tag_key'], safe='')}"
        try:
            current = api.call("GET", endpoint)
        except ApiError as error:
            if error.status == 404:
                return "missing"
            raise
        if args.mode == "verify-only":
            return "verified" if current["tag_value"] == row["tag_value"] else "changed"
        if (
            not row.get("update_time")
            or not row.get("updated_by")
            or not same_receipt(row, current)
        ):
            return "changed"
        api.call("DELETE", endpoint)
        return "deleted"

    def snapshot(asset):
        try:
            return asset, direct(api, asset), None
        except ApiError as error:
            return asset, None, str(error)

    if args.mode in {"verify-only", "cleanup"}:

        def verify(row):
            try:
                return verify_or_cleanup(row), None
            except ApiError as error:
                return None, str(error)

        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            rows = list(owned.values())
            outcomes = (
                pool.map(verify, rows)
                if args.mode == "verify-only"
                else map(verify, rows)
            )
            for row, (status, error) in zip(rows, outcomes, strict=True):
                key = key_of(row)
                if error:
                    report["errors"].append(error)
                    continue
                report["results"].append({"identity": key, "status": status})
                if args.mode == "cleanup" and status in {"missing", "deleted"}:
                    del owned[key]
                    manifest["created"] = list(owned.values())
                    save(args.manifest, manifest)
    else:
        assets, exclusions = discover(
            api, set(args.catalog or CATALOGS), set(args.schema or []), args.workers
        )
        report["inspected"] = dict(Counter(asset.kind for asset in assets))
        report["exclusions"] = exclusions
        pools = {
            kind: [asset for asset in assets if asset.kind == kind] for kind in COUNTS
        }
        volumes = ranked(pools["volume"], args.seed)[: limits["volume"]]
        tables = ranked(pools["table"], args.seed)[: limits["table"]]
        prefers = {
            "schema": {a.parts[:-1] for a in volumes},
            "column": {a.parts for a in tables},
        }
        selected = {
            kind: ranked(rows, args.seed, prefers.get(kind, ()))[: limits[kind]]
            for kind, rows in pools.items()
        }
        governed = {
            p["tag_key"] for p in api.items("/api/2.1/tag-policies", "tag_policies")
        }
        report["governed_keys_avoided"] = []
        report["preexisting"] = []
        chosen = [asset for rows in selected.values() for asset in rows]
        report["selected"] = [
            {"kind": a.kind, "name": a.name, "domain": a.domain} for a in chosen
        ]
        policy_scopes = {
            (kind, ".".join(asset.parts[:depth]))
            for asset in chosen
            for kind, depth in (("catalog", 1), ("schema", 2), ("table", 3))
            if depth <= len(asset.parts)
            and (depth < 3 or asset.kind in {"table", "view", "column"})
        }

        def policy_keys(scope):
            kind, name = scope
            endpoint = f"{UC}/policies/{kind}/{quote(name, safe='')}"
            return [
                ref["tag_key"]
                for policy in api.items(endpoint, "policies")
                for ref in policy.get("governed_tags", [])
            ]

        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            governed.update(
                itertools.chain.from_iterable(
                    pool.map(policy_keys, sorted(policy_scopes))
                )
            )
            okf = dict(
                zip(
                    volumes,
                    pool.map(lambda asset: has_okf(api, asset), volumes),
                    strict=True,
                )
            )
            for asset, current, error in pool.map(snapshot, chosen):
                if error:
                    report["errors"].append(error)
                    continue
                assert current is not None
                for key, row in sorted(current.items()):
                    report["preexisting"].append(
                        {
                            "kind": asset.kind,
                            "entity_name": asset.name,
                            "tag_key": key,
                            "sha256": hashlib.sha256(
                                json.dumps(row, sort_keys=True).encode()
                            ).hexdigest(),
                        }
                    )
                for key, value in tags(asset, okf.get(asset, False)).items():
                    row = {
                        "kind": asset.kind,
                        "entity_name": asset.name,
                        "tag_key": key,
                        "tag_value": value,
                    }
                    if key in governed:
                        report["governed_keys_avoided"].append(key)
                        status = "governed"
                    elif key in current:
                        status = (
                            "unchanged"
                            if current[key].get("tag_value") == value
                            else "conflict"
                        )
                        if status == "conflict":
                            row["existing_value"] = current[key].get("tag_value")
                    else:
                        status = "planned"
                    report["results"].append({**row, "status": status})

        report["governed_keys_avoided"] = sorted(set(report["governed_keys_avoided"]))
        if args.mode == "apply":

            def create(row):
                asset = Asset(row["kind"], tuple(row["entity_name"].split(".")))
                payload = {
                    key: row[key] for key in ("entity_name", "tag_key", "tag_value")
                }
                payload["entity_type"] = asset.api_type
                try:
                    return api.call("POST", TAG_API, json=payload), None
                except ApiError as error:
                    # An ambiguous write is never adopted as ours or replayed blindly.
                    return None, str(error)

            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                pending = [
                    item for item in report["results"] if item["status"] == "planned"
                ]
                for row, (receipt, error) in zip(
                    pending, pool.map(create, pending), strict=True
                ):
                    if error:
                        report["errors"].append(error)
                        row["status"] = "failed"
                        continue
                    assert receipt is not None
                    row["status"] = "created"
                    record = {
                        **{
                            k: row[k]
                            for k in ("kind", "entity_name", "tag_key", "tag_value")
                        },
                        **{k: receipt.get(k) for k in ("update_time", "updated_by")},
                    }
                    owned[key_of(record)] = record
                    manifest["created"] = list(owned.values())
                    save(args.manifest, manifest)
    report["summary"] = dict(Counter(row["status"] for row in report["results"]))
    report["seconds"] = round(time.monotonic() - start, 2)
    save(args.report, report)
    print(json.dumps({key: report[key] for key in ("mode", "summary", "seconds")}))
    return bool(
        report["errors"]
        or (
            args.mode in {"verify-only", "cleanup"} and report["summary"].get("changed")
        )
        or (args.mode == "verify-only" and report["summary"].get("missing"))
    )


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ApiError, ValueError, KeyError) as error:
        sys.exit(str(error))
