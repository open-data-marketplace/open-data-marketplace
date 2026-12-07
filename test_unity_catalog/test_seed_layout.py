"""Offline contracts for mixed catalog sizes; never contact a live catalog."""

import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import seed_unity_catalog_demo as seed
import simulate_unity_catalog as simulation


class LayoutTests(unittest.TestCase):
    def setUp(self):
        # Keep every generated fixture artifact under the task's evidence directory.
        self.evidence = (
            Path(__file__).resolve().parents[1] / "test-results" / "unity-mixed-layout"
        )
        self.evidence.mkdir(parents=True, exist_ok=True)

    def test_schema_copies_share_catalog_and_preserve_metadata(self):
        # Enlarge a catalog without changing its Data Domain or source table definitions.
        root = Path("/tmp/layout-contract")
        original = seed.plan(root, None, only_catalogs=["claims_data"])
        copied = seed.plan(root, None, "_large", "_copy01", ["claims_data"])
        for (kind, _, payload), (_, name, copy) in zip(original, copied):
            if kind == "catalogs":
                self.assertEqual(copy["name"], "claims_data_large")
                self.assertEqual(copy["properties"], payload["properties"])
            elif kind == "schemas":
                self.assertEqual(copy["name"], payload["name"] + "_copy01")
                self.assertEqual(copy["comment"], payload["comment"])
                self.assertEqual(copy["properties"], payload["properties"])
            else:
                self.assertEqual(copy["columns"], payload["columns"])
                self.assertEqual(copy["properties"], payload["properties"])
                self.assertEqual(
                    copy["schema_name"], payload["schema_name"] + "_copy01"
                )
                self.assertEqual(
                    name, f"claims_data_large.{copy['schema_name']}.{copy['name']}"
                )
                self.assertIn(f"/{copy['schema_name']}/", copy["storage_location"])

    def test_mixed_layout_counts_and_shared_catalog_deduplication(self):
        # Six ordinary catalogs plus two enlarged catalogs have exact independent child populations.
        group = {
            "catalogs": ["claims_data"],
            "catalog_suffixes": [f"_normal{i}" for i in range(6)],
        }
        large = {
            "catalogs": ["claims_data", "payments_data"],
            "catalog_suffixes": ["_large"],
            "schema_suffixes": [f"_copy{i}" for i in range(10)],
        }
        config = {"groups": [group, large, large]}
        objects = seed.layout_plan(Path("/tmp/layout-contract"), config)
        self.assertEqual(sum(k == "catalogs" for k, _, _ in objects), 8)
        self.assertEqual(sum(k == "schemas" for k, _, _ in objects), 26 * 12)
        self.assertEqual(sum(k == "tables" for k, _, _ in objects), 26 * 40)
        self.assertEqual(len(objects), len({(k, n) for k, n, _ in objects}))
        for kind, name, payload in objects:
            if kind == "tables":
                self.assertTrue(seed.matches(kind, payload, payload))
        self.assertEqual(
            objects, seed.layout_plan(Path("/tmp/layout-contract"), config)
        )

    def test_enlarge_existing_catalog_and_validate_selection(self):
        # Listing the empty schema suffix counts the originals once, never as an extra copy.
        config = {
            "groups": [{"catalogs": ["claims_data"], "schema_suffixes": ["", "_two"]}]
        }
        objects = seed.layout_plan(Path("/tmp/layout-contract"), config)
        self.assertEqual(sum(k == "catalogs" for k, _, _ in objects), 1)
        self.assertEqual(sum(k == "tables" for k, _, _ in objects), 80)
        for config in (
            {},
            {"groups": []},
            {"groups": [{"catalogs": ["unknown"]}]},
            {"groups": [{"schema_suffixes": ["../escape"]}]},
            {"groups": [{"catalog_suffixes": "copy"}]},
            {"groups": [{"copies": 10}]},
        ):
            with self.subTest(config=config), self.assertRaises(ValueError):
                seed.layout_plan(Path("/tmp/layout-contract"), config)

    def test_mixed_apply_rerun_preserves_files_and_rejects_conflicts(self):
        # One apply shares catalogs across schema copies and preserves existing registrations.
        objects = {}

        class Client:
            def __init__(self, _url):
                # Keep fixture operations entirely inside this test.
                pass

            def get(self, kind, name):
                # Serve the complete registration for preflight and readback.
                return objects.get((kind, name))

            def request(self, method, path, payload):
                # Capture unique registrations instead of contacting Unity Catalog.
                key = (
                    path.lstrip("/"),
                    ".".join(
                        payload[k]
                        for k in ("catalog_name", "schema_name", "name")
                        if k in payload
                    ),
                )
                assert method == "POST" and key not in objects
                objects[key] = payload

        with tempfile.TemporaryDirectory(dir=self.evidence) as directory:
            root = Path(directory)
            config = root / "layout.json"
            config.write_text(
                json.dumps(
                    {
                        "groups": [
                            {
                                "catalogs": ["claims_data"],
                                "schema_suffixes": ["_one", "_two"],
                            }
                        ]
                    }
                )
            )
            command = [
                seed.__file__,
                "--layout",
                str(config),
                "--data-root",
                str(root / "csv"),
                "--apply",
            ]
            with (
                patch.object(seed, "Client", Client),
                patch.object(sys, "argv", command),
                redirect_stdout(StringIO()),
            ):
                seed.main()
                files = {p: p.read_bytes() for p in root.rglob("*.csv")}
                seed.main()
                self.assertEqual(len(objects), 105)
                self.assertEqual(len(files), 80)
                self.assertEqual(
                    files, {p: p.read_bytes() for p in root.rglob("*.csv")}
                )
                objects["catalogs", "claims_data"]["comment"] = "Unrelated metadata"
                with self.assertRaisesRegex(RuntimeError, "Conflict"):
                    seed.main()
                self.assertEqual(len(objects), 105)

    def test_simulation_pins_mixed_baseline_and_isolates_mutations(self):
        # Layout changes invalidate receipts even when catalog/table totals stay equal.
        root = Path("/tmp/layout-contract")
        first = seed.layout_plan(
            root,
            {"groups": [{"catalogs": ["claims_data"], "schema_suffixes": ["_one"]}]},
        )
        second = seed.layout_plan(
            root,
            {"groups": [{"catalogs": ["claims_data"], "schema_suffixes": ["_two"]}]},
        )
        plans = [
            simulation.make_plan(
                1,
                "mixedtest",
                root,
                simulation.counts(objects),
                "_mutations",
                simulation.digest(objects),
            )
            for objects in (first, second)
        ]
        self.assertNotEqual(simulation.digest(plans[0]), simulation.digest(plans[1]))
        for plan in plans:
            simulation.validate_replica_plan(plan)
            self.assertTrue(
                all(
                    name.split(".")[0].endswith("_mutations")
                    for _, name, _ in plan["objects"]
                )
            )
            self.assertTrue(
                {name for _, name, _ in plan["objects"]}.isdisjoint(
                    name for _, name, _ in first
                )
            )

    def test_cli_layout_preview_is_offline_and_rejects_ambiguous_options(self):
        # Preview fixtures without API calls or CSV creation before choosing a live apply.
        with tempfile.TemporaryDirectory(dir=self.evidence) as directory:
            root = Path(directory)
            config = root / "layout.json"
            config.write_text(
                json.dumps(
                    {
                        "groups": [
                            {
                                "catalogs": ["claims_data"],
                                "schema_suffixes": ["_one", "_two"],
                            }
                        ]
                    }
                )
            )
            command = [
                sys.executable,
                seed.__file__,
                "--layout",
                str(config),
                "--data-root",
                str(root / "absent"),
            ]
            result = subprocess.run(
                command, check=False, capture_output=True, text=True, timeout=30
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("'catalogs': 1, 'schemas': 24, 'tables': 80", result.stdout)
            self.assertFalse((root / "absent").exists())
            simulation_command = [
                sys.executable,
                str(Path(seed.__file__).with_name("simulate_batch_01.py")),
                "--layout",
                str(config),
                "--simulation-id",
                "mixedcli",
                "--catalog-suffix",
                "_growth",
                "--data-root",
                str(root / "absent"),
                "--json",
            ]
            preview = subprocess.run(
                simulation_command,
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(preview.returncode, 0, preview.stderr)
            self.assertIn("baseline_digest", json.loads(preview.stdout))
            self.assertFalse((root / "absent").exists())
            result = subprocess.run(
                command + ["--schema-suffix", "_bad"],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("cannot be combined", result.stderr)


if __name__ == "__main__":
    unittest.main()
