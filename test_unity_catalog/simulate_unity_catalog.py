"""Shared, dependency-free runner for five additive Unity Catalog simulation batches.

Dry runs are offline. Mutations use supported REST create/delete operations only.
Unity Catalog 0.7 lacks table/column rename: replacement-renames get new table IDs.
"""

import argparse
import copy
import fcntl
import hashlib
import json
import math
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode, urlsplit
from urllib.request import Request, urlopen

import seed_unity_catalog_demo as seed

SIMULATION_SEED = "marketplace-unity-simulation-v1"


def counts(objects):
    # Growth is based on managed seed objects, never unrelated live catalogs.
    return {
        kind: sum(item[0] == kind for item in objects)
        for kind in ("catalogs", "schemas", "tables")
    }


def size_for_batch(batch, baseline):
    # Round fractions up so small fixtures still exercise a change and removal.
    before = dict(baseline)
    for _ in range(1, batch):
        additions = {kind: math.ceil(number / 10) for kind, number in before.items()}
        removed = math.ceil(before["tables"] / 100)
        before = {kind: before[kind] + additions[kind] for kind in before}
        before["tables"] -= removed
    added = {kind: math.ceil(number / 10) for kind, number in before.items()}
    changed = math.ceil(before["tables"] / 100)
    after = {kind: before[kind] + added[kind] for kind in before}
    after["tables"] -= changed
    return {
        "before": before,
        "added": added,
        "renamed_tables": changed,
        "removed_tables": changed,
        "after": after,
    }


def share(total, buckets, index):
    # Spread growth evenly, including remainders, rather than overshooting the planned total.
    return total // buckets + int(index < total % buckets)


def digest(value):
    # Persisted plans must stay identical when resuming after an interruption.
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def make_plan(
    batch, simulation_id, root, baseline, catalog_suffix="", baseline_digest=None
):
    # Keep every new catalog within a recognizable Data Domain prefix and isolated run namespace.
    if not 1 <= batch <= 5 or not re.fullmatch(r"[a-z][a-z0-9_]{0,23}", simulation_id):
        raise ValueError(
            "Use batch 1–5 and a simulation ID of 1–24 lowercase letters, digits or underscores, starting with a letter."
        )
    if re.fullmatch(r"[A-Za-z0-9_]*", catalog_suffix) is None:
        raise ValueError(
            "catalog suffix must contain only ASCII letters, digits or underscores"
        )
    sizes = size_for_batch(batch, baseline)
    additions = sizes["added"]
    if (
        additions["schemas"] < additions["catalogs"]
        or additions["tables"] < additions["schemas"]
    ):
        raise ValueError(
            "The baseline must provide at least one schema and table per new container."
        )
    if additions["tables"] < sizes["renamed_tables"] + sizes["removed_tables"]:
        raise ValueError(
            "Not enough new tables to isolate rename and removal operations."
        )
    objects = []
    domains = list(seed.PORTFOLIO_DOMAINS)
    for index in range(additions["catalogs"]):
        domain_key = domains[index % len(domains)]
        domain_name, prefix, _, _ = seed.PORTFOLIO_DOMAINS[domain_key]
        subject, entities = seed.PORTFOLIO_CATALOGS[domain_key][0]
        template = seed.build_portfolio_catalog(domain_key, subject, entities)
        catalog = (
            f"{prefix}_sim_{simulation_id}_b{batch:02d}_{index + 1:02d}{catalog_suffix}"
        )
        props = {
            "demo.seed": SIMULATION_SEED,
            "demo.simulation.id": simulation_id,
            "demo.simulation.batch": str(batch),
            "demo.data_domain": domain_name,
            "demo.domain": domain_key,
        }
        objects.append(
            (
                "catalogs",
                catalog,
                {
                    "name": catalog,
                    "comment": f"Isolated scan simulation batch {batch}: {domain_name}.",
                    "properties": props,
                },
            )
        )
        schema_count = share(additions["schemas"], additions["catalogs"], index)
        table_count = share(additions["tables"], additions["catalogs"], index)
        for schema_index in range(schema_count):
            original_schema = template["schemas"][
                schema_index % len(template["schemas"])
            ]
            cycle = schema_index // len(template["schemas"])
            schema_name = original_schema + (f"_extension_{cycle}" if cycle else "")
            schema_props = {**props, **template["schema_metadata"][original_schema]}
            objects.append(
                (
                    "schemas",
                    f"{catalog}.{schema_name}",
                    {
                        "name": schema_name,
                        "catalog_name": catalog,
                        "comment": f"Synthetic medallion simulation: {schema_name}.",
                        "properties": schema_props,
                    },
                )
            )
            templates = [
                table
                for table in template["tables"]
                if table["schema"] == original_schema
                and table["properties"]["demo.purpose"] != "temporary"
            ]
            for table_index in range(share(table_count, schema_count, schema_index)):
                table = templates[table_index % len(templates)]
                table_cycle = table_index // len(templates)
                name = table["name"] + (
                    f"_snapshot_{table_cycle}" if table_cycle else ""
                )
                qualified = f"{catalog}.{schema_name}.{name}"
                payload = {
                    "name": name,
                    "catalog_name": catalog,
                    "schema_name": schema_name,
                    "table_type": "EXTERNAL",
                    "data_source_format": "CSV",
                    "storage_location": (
                        root
                        / SIMULATION_SEED
                        / simulation_id
                        / catalog
                        / schema_name
                        / name
                        / ""
                    ).as_uri(),
                    "comment": f"Synthetic scan simulation table: {qualified}.",
                    "columns": [
                        seed.column_info(column, i)
                        for i, column in enumerate(table["columns"])
                    ],
                    "properties": {
                        **schema_props,
                        **table["properties"],
                        "demo.csv.header": "false",
                    },
                }
                objects.append(("tables", qualified, payload))
    # Interleave catalogs so changes cover different domains and medallion layers.
    tables = [item for item in objects if item[0] == "tables"]
    grouped = {}
    for item in tables:
        grouped.setdefault(item[2]["catalog_name"], []).append(item)
    candidates = [
        items[i]
        for i in range(max(map(len, grouped.values())))
        for items in grouped.values()
        if i < len(items)
    ]
    rename_count = sizes["renamed_tables"]
    renames = []
    for kind, old_name, payload in candidates[:rename_count]:
        renamed = copy.deepcopy(payload)
        renamed["name"] += f"_renamed_b{batch:02d}"
        renamed["properties"].update(
            {
                "demo.simulation.change": "replacement_rename",
                "demo.simulation.original_name": old_name,
            }
        )
        new_name = (
            f"{renamed['catalog_name']}.{renamed['schema_name']}.{renamed['name']}"
        )
        renames.append(
            {"old": (kind, old_name, payload), "new": (kind, new_name, renamed)}
        )
    removals = candidates[rename_count : rename_count + sizes["removed_tables"]]
    result = {
        "batch": batch,
        "simulation_id": simulation_id,
        "sizes": sizes,
        "objects": objects,
        "renames": renames,
        "removals": removals,
    }
    # Keep existing empty-suffix plans and journal hashes byte-compatible.
    if catalog_suffix:
        result["catalog_suffix"] = catalog_suffix
    if baseline_digest is not None:
        result["baseline_digest"] = baseline_digest
    return result


def validate_replica_plan(plan):
    # A suffixed rehearsal may mutate only its own generated registrations, never another replica's objects.
    suffix = plan.get("catalog_suffix", "")
    if not suffix:
        return
    if re.fullmatch(r"[A-Za-z0-9_]+", suffix) is None:
        raise ValueError("Invalid replica catalog suffix")
    simulation_id, batch = plan["simulation_id"], plan["batch"]
    expected_catalogs = {
        f"{seed.PORTFOLIO_DOMAINS[domain][1]}_sim_{simulation_id}_b{batch:02d}_{index + 1:02d}{suffix}"
        for index, domain in (
            (index, list(seed.PORTFOLIO_DOMAINS)[index % len(seed.PORTFOLIO_DOMAINS)])
            for index in range(plan["sizes"]["added"]["catalogs"])
        )
    }
    objects = {(kind, name): payload for kind, name, payload in plan["objects"]}
    if len(objects) != len(plan["objects"]):
        raise RuntimeError("Duplicate replica plan identities; nothing modified")
    if {name for kind, name in objects if kind == "catalogs"} != expected_catalogs:
        raise RuntimeError("Cross-replica catalog target; nothing modified")
    for (kind, name), payload in objects.items():
        if kind not in {"catalogs", "schemas", "tables"}:
            raise RuntimeError("Unsupported replica object target; nothing modified")
        catalog = payload["name"] if kind == "catalogs" else payload.get("catalog_name")
        qualified = ".".join(
            payload[field]
            for field in ("catalog_name", "schema_name", "name")
            if field in payload
        )
        props = payload.get("properties", {})
        if (
            catalog not in expected_catalogs
            or name != qualified
            or props.get("demo.simulation.id") != simulation_id
            or props.get("demo.simulation.batch") != str(batch)
        ):
            raise RuntimeError("Cross-replica object target; nothing modified")
        if (
            kind == "tables"
            and ("schemas", f"{catalog}.{payload['schema_name']}") not in objects
        ):
            raise RuntimeError("Replica parent schema missing; nothing modified")
        if kind == "tables":
            # CSV writes stay underneath this simulation's own generated table path.
            location = urlsplit(payload["storage_location"])
            if (
                location.scheme != "file"
                or location.netloc
                or Path(unquote(location.path)).parts[-5:]
                != (
                    SIMULATION_SEED,
                    simulation_id,
                    catalog,
                    payload["schema_name"],
                    payload["name"],
                )
            ):
                raise RuntimeError("Cross-replica CSV target; nothing modified")
    # Mutation authority comes from exact membership of the prepared originals, not a matching suffix alone.
    targets = [entry["old"] for entry in plan["renames"]] + list(plan["removals"])
    if len({(kind, name) for kind, name, _ in targets}) != len(targets):
        raise RuntimeError("Duplicate replica mutation target; nothing modified")
    if any(
        kind != "tables" or objects.get((kind, name)) != payload
        for kind, name, payload in targets
    ):
        raise RuntimeError("Cross-replica mutation target; nothing modified")
    for entry in plan["renames"]:
        kind, old_name, old = entry["old"]
        new_kind, new_name, new = entry["new"]
        if (
            new_kind != kind
            or new_name != old_name + f"_renamed_b{batch:02d}"
            or new.get("catalog_name") != old["catalog_name"]
            or new.get("schema_name") != old["schema_name"]
            or new.get("storage_location") != old["storage_location"]
        ):
            raise RuntimeError("Cross-replica replacement target; nothing modified")


class Client:
    # Only supported REST operations are used; provider response bodies are never logged.
    def __init__(self, url, timeout=30):
        self.url = url.rstrip("/")
        self.timeout = timeout

    def request(self, method, path, body=None):
        # An uncertain mutation is resumed through the journal, never blindly retried.
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if token := os.environ.get("UNITY_CATALOG_TOKEN"):
            headers["Authorization"] = f"Bearer {token}"
        request = Request(
            self.url + path,
            data=json.dumps(body).encode() if body is not None else None,
            method=method,
            headers=headers,
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
                # UC 0.7 returns a plain-text acknowledgement for successful deletes.
                if method == "DELETE":
                    return {}
                try:
                    return json.loads(raw) if raw else {}
                except (ValueError, UnicodeDecodeError):
                    raise RuntimeError(
                        f"{method} {path}: invalid JSON response; body withheld."
                    ) from None
        except HTTPError as exc:
            status = exc.code
            exc.close()
            if method == "GET" and status == 404:
                return None
            raise RuntimeError(
                f"{method} {path}: HTTP {status}; response body withheld."
            ) from None
        except (URLError, TimeoutError, OSError):
            raise RuntimeError(
                f"{method} {path}: connection failed or timed out; resume the same batch to verify its outcome."
            ) from None

    def matches(self, existing, expected):
        # Platform adapters may account for native storage formats while preserving the same fixture ownership checks.
        return matches(existing, expected)

    def provider_id(self, kind, value):
        # Providers without native namespace IDs may supply explicit generation evidence through their adapter.
        return provider_id(kind, value)

    def after_create(self, kind, name, payload, rows):
        # CSV fixtures are already populated locally; managed providers can complete their own data write here.
        return None

    def get(self, kind, name):
        # Qualified identifiers are encoded as one path segment.
        return self.request("GET", "/" + kind + "/" + quote(name, safe=""))

    def listing(self, kind, **parents):
        # A failed page or repeated token prevents a false baseline completeness claim.
        token = None
        seen = set()
        result = []
        while True:
            query = {**parents, "max_results": 50}
            if token:
                query["page_token"] = token
            payload = self.request("GET", "/" + kind + "?" + urlencode(query))
            if not isinstance(payload, dict) or not isinstance(payload.get(kind), list):
                raise RuntimeError(f"Incomplete or unavailable {kind} inventory.")  # noqa: TRY004 - provider availability is not an argument type error
            result.extend(payload[kind])
            token = payload.get("next_page_token")
            if not token:
                return result
            if token in seen:
                raise RuntimeError(
                    f"Repeated pagination token for {kind}; no mutations performed."
                )
            seen.add(token)


def matches(existing, expected):
    # Refuse overwriting anything whose ownership or original metadata changed.
    for key, value in expected.items():
        if key == "columns":
            actual = existing.get(key, [])
            if len(actual) != len(value):
                return False
            if any(
                any(a.get(field) != b.get(field) for field in b)
                for a, b in zip(actual, value, strict=True)
            ):
                return False
        elif existing.get(key) != value:
            return False
    return True


def provider_id(kind, value):
    # Stable table IDs fence destructive operations against name reuse.
    field = {"catalogs": "id", "schemas": "schema_id", "tables": "table_id"}[kind]
    identifier = value.get(field)
    if not identifier:
        raise RuntimeError(
            f"Missing stable provider identifier for {kind}; operation refused."
        )
    return identifier


def atomic_json(path, value):
    # Flush a complete journal before replacing its previous version.
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump(value, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def operations(plan):
    # Create replacements before deleting originals, retaining CSV files and source IDs in the ledger.
    result = [("create", item) for item in plan["objects"]]
    result += [("create", rename["new"]) for rename in plan["renames"]]
    result += [("delete", rename["old"]) for rename in plan["renames"]]
    result += [("delete", item) for item in plan["removals"]]
    return result


def verify_final(client, plan, journal):
    # A completed rerun is read-only and verifies both surviving identities and deleted locators.
    removed = {item[1] for item in plan["removals"]} | {
        rename["old"][1] for rename in plan["renames"]
    }
    expected = [item for item in plan["objects"] if item[1] not in removed]
    expected += [rename["new"] for rename in plan["renames"]]
    for kind, name, payload in expected:
        existing = client.get(kind, name)
        entry = journal["operations"][f"create:{kind}:{name}"]
        if (
            existing is None
            or not client.matches(existing, payload)
            or client.provider_id(kind, existing) != entry["provider_id"]
        ):
            raise RuntimeError(
                f"Final inventory or identity differs: {kind}/{name}; nothing overwritten."
            )
    for name in removed:
        if client.get("tables", name) is not None:
            raise RuntimeError(
                f"Deleted locator was recreated: tables/{name}; nothing deleted."
            )
    return counts(expected)


def check_baseline(client, baseline_objects):
    # Require the expanded base seed without counting or modifying unrelated demo assets.
    catalog_names = {name for kind, name, _ in baseline_objects if kind == "catalogs"}
    live = {item["name"] for item in client.listing("catalogs")}
    if catalog_names - live:
        raise RuntimeError(
            "Expanded base seed is incomplete. Apply seed_unity_catalog_demo.py first."
        )
    for catalog in sorted(catalog_names):
        schemas = {
            name.split(".", 1)[1]
            for kind, name, _ in baseline_objects
            if kind == "schemas" and name.startswith(catalog + ".")
        }
        actual = {
            item["name"] for item in client.listing("schemas", catalog_name=catalog)
        }
        if schemas - actual:
            raise RuntimeError(
                f"Base schemas missing in {catalog}; no mutations performed."
            )
        for schema in sorted(schemas):
            prefix = f"{catalog}.{schema}."
            tables = {
                name[len(prefix) :]
                for kind, name, _ in baseline_objects
                if kind == "tables" and name.startswith(prefix)
            }
            actual = {
                item["name"]
                for item in client.listing(
                    "tables", catalog_name=catalog, schema_name=schema
                )
            }
            if tables - actual:
                raise RuntimeError(
                    f"Base tables missing in {catalog}.{schema}; no mutations performed."
                )


def verify_prepared(client, plan, journal):
    # Marketplace needs a chance to import the original identities before their mutation.
    for kind, name, payload in plan["objects"]:
        existing = client.get(kind, name)
        entry = journal["operations"][f"create:{kind}:{name}"]
        if (
            existing is None
            or not client.matches(existing, payload)
            or client.provider_id(kind, existing) != entry["provider_id"]
        ):
            raise RuntimeError(
                f"Prepared inventory or identity differs: {kind}/{name}; nothing overwritten."
            )


def execute(client, plan, journal_path, rows=5, phase="prepare"):
    # Journal every mutation and retain original IDs so an interrupted batch resumes safely.
    validate_replica_plan(plan)
    if phase not in ("prepare", "mutate"):
        raise ValueError("Choose prepare or mutate.")
    contract = digest({"plan": plan, "url": client.url, "rows": rows})
    journal = (
        json.loads(journal_path.read_text())
        if journal_path.exists()
        else {
            "contract": contract,
            "url": client.url,
            "batch": plan["batch"],
            "simulation_id": plan["simulation_id"],
            "sizes": plan["sizes"],
            "operations": {},
            "complete": False,
        }
    )
    if journal.get("contract") != contract:
        raise RuntimeError(
            "Saved batch configuration differs; restore the same script, URL, data root and row count."
        )
    if journal["complete"]:
        verify_final(client, plan, journal)
        return journal
    if phase == "mutate" and not journal.get("prepared"):
        raise RuntimeError(
            "Prepare this batch first, run a Marketplace scan, then use --phase mutate."
        )
    prepared_keys = {f"create:{kind}:{name}" for kind, name, _ in plan["objects"]}
    if phase == "prepare" and any(
        key not in prepared_keys for key in journal["operations"]
    ):
        raise RuntimeError("Mutation is already underway; resume with --phase mutate.")
    selected = (
        operations(plan)
        if phase == "mutate"
        else [("create", item) for item in plan["objects"]]
    )
    # Check every destination before writing files or sending the first mutation.
    for action, (kind, name, payload) in selected:
        if action != "create":
            continue
        key = f"create:{kind}:{name}"
        entry = journal["operations"].get(key)
        if entry and entry.get("done"):
            continue
        existing = client.get(kind, name)
        if existing is not None and (
            not entry or not client.matches(existing, payload)
        ):
            raise RuntimeError(
                f"Destination collision: {kind}/{name}; nothing overwritten."
            )
    for action, (kind, name, payload) in selected:
        key = f"{action}:{kind}:{name}"
        entry = journal["operations"].get(key)
        if entry and entry.get("done"):
            continue
        existing = client.get(kind, name)
        if action == "create":
            if existing is not None and (
                not entry or not client.matches(existing, payload)
            ):
                raise RuntimeError(
                    f"Destination changed: {kind}/{name}; nothing overwritten."
                )
            if kind == "tables":
                seed.write_data(payload, rows)
            if not entry:
                journal["operations"][key] = {"intent": True}
                atomic_json(journal_path, journal)
            if existing is None:
                client.request("POST", "/" + kind, payload)
            existing = client.get(kind, name)
            if existing is None or not client.matches(existing, payload):
                raise RuntimeError(f"Create readback differs: {kind}/{name}.")
            client.after_create(kind, name, payload, rows)
            journal["operations"][key] = {
                "done": True,
                "provider_id": client.provider_id(kind, existing),
                "qualified_name": name,
            }
        else:
            original = journal["operations"][f"create:{kind}:{name}"]["provider_id"]
            if existing is not None and (
                client.provider_id(kind, existing) != original
                or not client.matches(existing, payload)
            ):
                raise RuntimeError(
                    f"Identity or metadata changed: {kind}/{name}; deletion refused."
                )
            if existing is None and not entry:
                raise RuntimeError(
                    f"Object disappeared before deletion: {kind}/{name}; investigate before resuming."
                )
            journal["operations"][key] = {
                "intent": True,
                "provider_id": original,
                "qualified_name": name,
            }
            atomic_json(journal_path, journal)
            if existing is not None:
                client.request("DELETE", "/" + kind + "/" + quote(name, safe=""))
            if client.get(kind, name) is not None:
                raise RuntimeError(f"Delete readback failed: {kind}/{name}.")
            journal["operations"][key]["done"] = True
        atomic_json(journal_path, journal)
    if phase == "prepare":
        verify_prepared(client, plan, journal)
        journal["prepared"] = True
        journal["prepared_at"] = datetime.now(timezone.utc).isoformat()  # noqa: UP017 - Python 3.10 compatibility
        atomic_json(journal_path, journal)
        return journal
    journal["surviving_batch_objects"] = verify_final(client, plan, journal)
    journal["complete"] = True
    journal["completed_at"] = datetime.now(timezone.utc).isoformat()  # noqa: UP017 - Python 3.10 compatibility
    atomic_json(journal_path, journal)
    return journal


def run(batch):
    # The five entry points share one validated plan and resume contract.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--simulation-id",
        default="demo",
        help="Reuse the same ID for all five ordered batches.",
    )
    parser.add_argument("--url", default="http://localhost:8081/api/2.1/unity-catalog")
    parser.add_argument(
        "--catalog-suffix",
        default="",
        help="Select one independent suffixed seed; reuse for all five batches.",
    )
    parser.add_argument(
        "--data-root",
        type=Path,
        default=Path(os.environ.get("UC_DOCS_ROOT", "/tmp/uc-docs")),
    )
    parser.add_argument(
        "--state-dir", type=Path, default=Path(__file__).parent / ".simulation-state"
    )
    parser.add_argument(
        "--layout",
        type=Path,
        help="Seed JSON layout used as the immutable mixed-size baseline",
    )
    parser.add_argument(
        "--databricks-warehouse-id",
        help="Use managed Delta fixture writes through this SQL warehouse; token stays in UNITY_CATALOG_TOKEN",
    )
    parser.add_argument("--rows", type=int, default=5)
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument(
        "--json", action="store_true", help="Print the full plan and mutation locators."
    )
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--phase",
        choices=("prepare", "mutate"),
        default="prepare",
        help="Prepare additions, scan them in Marketplace, then mutate and scan again.",
    )
    args = parser.parse_args()
    parsed_url = urlsplit(args.url)
    if (
        parsed_url.scheme not in ("http", "https")
        or not parsed_url.hostname
        or parsed_url.username
        or parsed_url.password
        or parsed_url.query
        or parsed_url.fragment
    ):
        parser.error(
            "Use an HTTP(S) API URL without credentials, query or fragment; use UNITY_CATALOG_TOKEN for authentication."
        )
    if args.databricks_warehouse_id and (
        parsed_url.scheme != "https"
        or not parsed_url.hostname.endswith(".databricks.com")
        or parsed_url.port not in (None, 443)
        or parsed_url.path.rstrip("/") != "/api/2.1/unity-catalog"
        or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", args.databricks_warehouse_id
        )
    ):
        parser.error(
            "Managed Delta fixtures require the HTTPS Databricks Unity Catalog URL and a warehouse ID"
        )
    if not 1 <= args.rows <= 10000 or not 1 <= args.timeout <= 300:
        parser.error("Rows must be 1–10000 and timeout 1–300 seconds.")
    root = args.data_root.expanduser().absolute()
    # Pin the entire mixed baseline in every journal, not only its aggregate size.
    baseline_digest = None
    if args.layout:
        if not args.catalog_suffix:
            parser.error(
                "--layout requires a nonempty --catalog-suffix for isolated simulation additions"
            )
        baseline_objects = seed.layout_plan(root, json.loads(args.layout.read_text()))
        baseline_digest = digest(baseline_objects)
    else:
        baseline_objects = seed.plan(root, None, args.catalog_suffix)
    baseline = counts(baseline_objects)
    plan = make_plan(
        batch, args.simulation_id, root, baseline, args.catalog_suffix, baseline_digest
    )
    if args.json:
        print(json.dumps(plan, indent=2))
    else:
        print(
            f"Simulation {args.simulation_id}, batch {batch}: {json.dumps(plan['sizes'])}"
        )
        print(
            "Renames are explicit delete/recreate replacements with NEW provider IDs; no native table/column rename is available in UC 0.7."
        )
    if not args.apply:
        print(
            "Dry run only: no API calls or file writes. Use --apply to run this batch.",
            file=sys.stderr if args.json else sys.stdout,
        )
        return
    state = args.state_dir.expanduser().absolute() / args.simulation_id
    state.mkdir(parents=True, exist_ok=True)
    # A local lock prevents overlapping simulation scripts that share their journal directory.
    with (state / "simulation.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(
                "Another simulation batch is running; wait for it to complete."
            ) from None
        if args.databricks_warehouse_id:
            # The portable plan and journal remain identical; only provider writes and native readback comparison differ.
            from databricks_fixtures import DatabricksFixtureClient

            client = DatabricksFixtureClient(
                "https://" + parsed_url.hostname,
                args.databricks_warehouse_id,
                {name for kind, name, payload in plan["objects"] if kind == "catalogs"},
                args.timeout,
            )
        else:
            client = Client(args.url, args.timeout)
        for previous in range(1, batch):
            previous_plan = make_plan(
                previous,
                args.simulation_id,
                root,
                baseline,
                args.catalog_suffix,
                baseline_digest,
            )
            path = state / f"batch_{previous:02d}.json"
            if not path.exists() or not json.loads(path.read_text()).get("complete"):
                raise RuntimeError(
                    f"Batch {previous} must finish first, using this simulation ID and state directory."
                )
            journal = json.loads(path.read_text())
            if journal["contract"] != digest(
                {"plan": previous_plan, "url": client.url, "rows": args.rows}
            ):
                raise RuntimeError(
                    "Previous batch configuration differs; restore its original arguments."
                )
            verify_final(client, previous_plan, journal)
        check_baseline(client, baseline_objects)
        journal = execute(
            client, plan, state / f"batch_{batch:02d}.json", args.rows, phase=args.phase
        )
        if journal["complete"]:
            print(
                f"Verified completed batch {batch}: {journal['surviving_batch_objects']}."
            )
            print(
                "Run another Marketplace scan to observe replacements/removals, then proceed to the next batch."
            )
        else:
            print(f"Prepared batch {batch}: {plan['sizes']['added']} additions.")
            print(
                "Run a Marketplace scan NOW, then rerun this script with --apply --phase mutate and the same arguments."
            )
        print(f"Ledger: {state / f'batch_{batch:02d}.json'}")


def main(batch):
    # Keep connection/provider failures sanitized at every public entry point.
    try:
        run(batch)
    except (RuntimeError, ValueError, OSError, KeyError) as exc:
        if isinstance(exc, RuntimeError):
            print(f"ERROR: {exc}", file=sys.stderr)
        else:
            print(
                "ERROR: Invalid local configuration, plan or journal; nothing outside this simulation is modified.",
                file=sys.stderr,
            )
        raise SystemExit(1) from None
