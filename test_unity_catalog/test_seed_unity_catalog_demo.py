"""Regression checks for additive medallion discovery fixtures, using no dependencies."""

import ast
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

import seed_unity_catalog_demo as seed


class SeedTests(unittest.TestCase):
    # Validate filtering coverage and preserve the original objects as a stable contract.
    def test_layout_and_legacy_compatibility(self):
        source = ast.parse(Path(seed.__file__).read_text())
        manifest_assignment = next(
            node
            for node in source.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "MANIFEST"
                for target in node.targets
            )
        )
        legacy = ast.literal_eval(manifest_assignment.value)
        for original, expanded in zip(legacy, seed.MANIFEST):
            self.assertEqual(
                original["tables"], expanded["tables"][: len(original["tables"])]
            )
            self.assertEqual(original["schemas"], expanded["schemas"][:2])
        objects = seed.plan(Path("/tmp/demo-contract"), None)
        self.assertEqual(
            {
                kind: sum(k == kind for k, _, _ in objects)
                for kind in ("catalogs", "schemas", "tables")
            },
            {"catalogs": 100, "schemas": 1220, "tables": 5700},
        )
        self.assertEqual(len(objects), len({(kind, name) for kind, name, _ in objects}))
        for domain in seed.MANIFEST:
            metadata = domain["schema_metadata"]
            self.assertEqual(
                {m["demo.layer"] for m in metadata.values()},
                {"raw", "bronze", "clean", "silver", "gold", "experimental"},
            )
            self.assertEqual(
                {m["demo.environment"] for m in metadata.values()},
                {"production", "dev", "test", "sandbox"},
            )
            for table in domain["tables"]:
                if table["schema"] not in metadata:
                    continue
                columns = table["columns"]
                self.assertEqual(
                    [c["name"] for c in columns[-2:]], ["created_at", "updated_at"]
                )
                self.assertTrue(all(not c["nullable"] for c in columns[-2:]))
                self.assertEqual(len(columns), len({c["name"] for c in columns}))
                if table.get("properties", {}).get("demo.purpose") != "business":
                    continue
                names = {c["name"] for c in columns}
                layer = metadata[table["schema"]]["demo.layer"]
                if layer in ("clean", "silver", "gold"):
                    self.assertFalse(names & seed.TECHNICAL_COLUMNS)
                elif layer in ("raw", "bronze"):
                    self.assertIn("_ingest_batch_id", names)

    def test_all_previous_definitions_remain_identical(self):
        # Protect all twenty previously shipped catalogs, including CSV paths and comments.
        legacy_catalogs = {
            "customer_data",
            "finance_ledger",
            "workforce_data",
            "technology_operations",
            "reinsurance_data",
            "risk_analytics",
            "banking_data",
            "life_pensions",
            "nonlife_insurance",
            "international_reference",
            "claims_data",
            "underwriting_data",
            "distribution_data",
            "investment_data",
            "payments_data",
            "compliance_data",
            "actuarial_data",
            "operations_data",
            "marketing_data",
            "procurement_data",
        }
        objects = [
            item
            for item in seed.plan(Path("/tmp/legacy-contract"), None)
            if item[1].split(".")[0] in legacy_catalogs
        ]
        self.assertEqual(len(objects), 1180)
        digest = hashlib.sha256(
            json.dumps(objects, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        self.assertEqual(
            digest, "252d0705c71685e822f3da56de5db1c7a18f9f655c7e47dc30811e7750532299"
        )

    def test_catalog_suffix_isolates_names_references_and_paths(self):
        # Copies retain business metadata while using independent catalog and file identities.
        root = Path("/tmp/suffix-contract")
        original = seed.plan(root, ["claims"])
        self.assertEqual(original, seed.plan(root, ["claims"], ""))
        copied = seed.plan(root, ["claims"], "_scale01")
        self.assertEqual(len(original), len(copied))
        for (kind, name, payload), (copy_kind, copy_name, copy) in zip(
            original, copied
        ):
            self.assertEqual(kind, copy_kind)
            self.assertEqual(
                copy_name, name.replace("claims_data", "claims_data_scale01", 1)
            )
            expected = dict(payload)
            if kind == "catalogs":
                expected["name"] += "_scale01"
            else:
                expected["catalog_name"] += "_scale01"
            if kind == "tables":
                expected["storage_location"] = payload["storage_location"].replace(
                    "/claims_data/", "/claims_data_scale01/"
                )
            self.assertEqual(copy, expected)
            self.assertTrue(seed.matches(kind, copy, copy))
        self.assertEqual(original, seed.plan(root, ["claims"]))
        self.assertTrue(
            {name for _, name, _ in copied}.isdisjoint(
                name for _, name, _ in seed.plan(root, ["claims"], "_scale02")
            )
        )

    def test_suffixed_apply_reuses_matching_objects_and_files(self):
        # An isolated client proves suffix reruns reuse registrations without touching live UC.
        objects = {}

        class MemoryClient:
            def __init__(self, _url):
                # Keep registrations in this test instead of opening network connections.
                pass

            def get(self, kind, name):
                # Read back the exact registration required by the seed's conflict checks.
                return objects.get((kind, name))

            def request(self, method, path, payload):
                # Duplicate registrations fail just as they would at the catalog service.
                self_kind = path.removeprefix("/")
                name = ".".join(
                    payload[k]
                    for k in ("catalog_name", "schema_name", "name")
                    if k in payload
                )
                assert method == "POST"
                assert (self_kind, name) not in objects
                objects[self_kind, name] = payload

        with tempfile.TemporaryDirectory() as directory:
            command = [
                seed.__file__,
                "--domains",
                "claims",
                "--catalog-suffix",
                "_scale01",
                "--data-root",
                directory,
                "--apply",
            ]
            with (
                patch.object(sys, "argv", command),
                patch.object(seed, "Client", MemoryClient),
            ):
                with redirect_stdout(StringIO()):
                    seed.main()
                files = {p: p.read_bytes() for p in Path(directory).rglob("*.csv")}
                self.assertEqual(len(files), 40)
                output = StringIO()
                with redirect_stdout(output):
                    seed.main()
                self.assertIn("0 created, 53 already present", output.getvalue())
                self.assertEqual(len(objects), 53)
                self.assertEqual(files, {p: p.read_bytes() for p in files})

    def test_invalid_suffix_is_rejected_before_io(self):
        # Reject qualified-name separators and filesystem escapes before contacting any server.
        for suffix in ("../copy", ".copy", " copy", "-copy", "é", "copy\n"):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                seed.plan(Path("/tmp/suffix-contract"), None, suffix)
        result = subprocess.run(
            [sys.executable, seed.__file__, "--catalog-suffix", "../copy", "--apply"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("catalog suffix must contain", result.stderr)

    def test_portfolios_cover_existing_data_domains(self):
        # Every canonical Data Domain gets eight recognizable portfolios without inventing IDs.
        portfolios = [catalog for catalog in seed.MANIFEST if "properties" in catalog]
        self.assertEqual(len(portfolios), 80)
        for key, (name, prefix, _, _) in seed.PORTFOLIO_DOMAINS.items():
            catalogs = [catalog for catalog in portfolios if catalog["domain"] == key]
            self.assertEqual(len(catalogs), 8)
            for catalog in catalogs:
                self.assertTrue(catalog["catalog"].startswith(prefix + "_"))
                self.assertEqual(catalog["properties"]["demo.data_domain"], name)
                self.assertEqual(len(catalog["schemas"]), 12)
                self.assertEqual(len(catalog["tables"]), 60)
                for table in catalog["tables"]:
                    if table["properties"]["demo.purpose"] != "business":
                        continue
                    layer = catalog["schema_metadata"][table["schema"]]["demo.layer"]
                    prefixes = {
                        "raw": ("src_",),
                        "bronze": ("stg_",),
                        "clean": ("cln_",),
                        "silver": ("ent_",),
                        "gold": ("dim_", "fact_", "agg_"),
                    }
                    self.assertTrue(table["name"].startswith(prefixes[layer]))
        selected = seed.plan(Path("/tmp/domain-contract"), ["bank"])
        self.assertEqual(sum(kind == "catalogs" for kind, _, _ in selected), 9)
        self.assertEqual(sum(kind == "schemas" for kind, _, _ in selected), 110)
        self.assertEqual(sum(kind == "tables" for kind, _, _ in selected), 528)

    def test_domain_selection_and_dry_run(self):
        # A preview must work offline and leave its data root untouched.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "absent"
            result = subprocess.run(
                [
                    sys.executable,
                    seed.__file__,
                    "--catalog-suffix",
                    "_scale01",
                    "--domains",
                    "claims",
                    "--data-root",
                    str(root),
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=240,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("'catalogs': 1, 'schemas': 12, 'tables': 40", result.stdout)
            self.assertIn("claims_data_scale01", result.stdout)
            self.assertFalse(root.exists())
            self.assertTrue(
                all(
                    payload.get("catalog_name", "claims_data") == "claims_data"
                    for _, _, payload in seed.plan(root, ["claims"])
                )
            )

    def test_apply_rerun_and_conflicts(self):
        # A local REST fixture exercises complete CLI creation, readback, and safe reruns.
        objects = {}
        posts = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                # Keep regression output focused on assertions rather than HTTP traffic.
                pass

            def do_GET(self):
                # Return full objects just as the catalog readback contract requires.
                key = unquote(self.path).removeprefix("/api/2.1/unity-catalog/")
                payload = objects.get(key)
                self.send_response(200 if payload is not None else 404)
                self.end_headers()
                self.wfile.write(json.dumps(payload).encode())

            def do_POST(self):
                # Store each new object under its qualified catalog name.
                payload = json.loads(
                    self.rfile.read(int(self.headers["Content-Length"]))
                )
                kind = self.path.rsplit("/", 1)[-1]
                name = ".".join(
                    payload[k]
                    for k in ("catalog_name", "schema_name", "name")
                    if k in payload
                )
                key = f"{kind}/{name}"
                if key in objects:
                    self.send_response(409)
                else:
                    objects[key] = payload
                    posts.append(key)
                    self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                command = [
                    sys.executable,
                    seed.__file__,
                    "--apply",
                    "--data-root",
                    directory,
                    "--url",
                    f"http://127.0.0.1:{server.server_port}/api/2.1/unity-catalog",
                ]
                first = subprocess.run(
                    command, check=False, capture_output=True, text=True, timeout=240
                )
                self.assertEqual(first.returncode, 0, first.stderr)
                self.assertEqual(len(posts), 7020)
                files = list(Path(directory).rglob("*.csv"))
                self.assertEqual(len(files), 5700)
                for file in files:
                    with file.open(newline="") as stream:
                        rows = list(csv.reader(stream))
                    self.assertEqual(len(rows), 5)
                    catalog, schema, table = file.parts[-4:-1]
                    self.assertTrue(
                        all(
                            len(row)
                            == len(
                                objects[f"tables/{catalog}.{schema}.{table}"]["columns"]
                            )
                            for row in rows
                        )
                    )
                second = subprocess.run(
                    command, check=False, capture_output=True, text=True, timeout=240
                )
                self.assertEqual(second.returncode, 0, second.stderr)
                self.assertIn("0 created, 7020 already present", second.stdout)
                self.assertEqual(len(posts), 7020)
                changed_rows = subprocess.run(
                    command + ["--rows", "6"],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=240,
                )
                self.assertNotEqual(changed_rows.returncode, 0)
                self.assertIn("Existing file differs; preserved", changed_rows.stderr)
                objects["catalogs/customer_data"]["comment"] = "unrelated catalog"
                conflict = subprocess.run(
                    command, check=False, capture_output=True, text=True, timeout=240
                )
                self.assertNotEqual(conflict.returncode, 0)
                self.assertIn("Conflict:", conflict.stderr)
                self.assertEqual(len(posts), 7020)
        finally:
            server.shutdown()
            server.server_close()
            worker.join()


if __name__ == "__main__":
    unittest.main()
