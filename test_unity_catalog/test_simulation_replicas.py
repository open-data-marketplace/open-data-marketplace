"""Offline replica safety and restart tests; no live provider or Marketplace writes."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import simulate_unity_catalog as simulation
from test_simulate_unity_catalog import SMALL_BASELINE, FixtureServer


class ReplicaSimulationTests(unittest.TestCase):
    def test_empty_suffix_keeps_original_contract(self):
        # Existing default plans and journal hashes must remain unchanged.
        for batch in range(1, 6):
            root = Path("/tmp/replica-compatibility")
            default = simulation.make_plan(batch, "compatibility", root, SMALL_BASELINE)
            self.assertEqual(
                default,
                simulation.make_plan(batch, "compatibility", root, SMALL_BASELINE, ""),
            )
            self.assertNotIn("catalog_suffix", default)

    def test_disjoint_plans_and_per_replica_rounding(self):
        # The existing seed defines each baseline independently, including child paths.
        with tempfile.TemporaryDirectory() as directory:
            root, seen = Path(directory), set()
            for suffix, sid in [("_scale01", "replica01"), ("_scale02", "replica02")]:
                objects = simulation.seed.plan(root, None, suffix)
                baseline = simulation.counts(objects)
                self.assertEqual(
                    baseline, {"catalogs": 100, "schemas": 1220, "tables": 5700}
                )
                keys = {(kind, name) for kind, name, _ in objects}
                for batch in range(1, 6):
                    plan = simulation.make_plan(batch, sid, root, baseline, suffix)
                    simulation.validate_replica_plan(plan)
                    self.assertEqual(
                        plan["sizes"], simulation.size_for_batch(batch, baseline)
                    )
                    keys.update((kind, name) for kind, name, _ in plan["objects"])
                    keys.update((r["new"][0], r["new"][1]) for r in plan["renames"])
                self.assertFalse(keys & seen)
                seen.update(keys)
            self.assertEqual(list(root.iterdir()), [])

    def test_prepare_mutate_rerun_and_uncertain_operations(self):
        # Durable intents recover lost create/delete acknowledgements separately for each replica.
        with FixtureServer() as fixture, tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            client, completed = simulation.Client(fixture.url), []
            for suffix, sid in [("_scale01", "replica01"), ("_scale02", "replica02")]:
                plan = simulation.make_plan(1, sid, root, SMALL_BASELINE, suffix)
                path = root / sid / "batch_01.json"
                with self.assertRaisesRegex(RuntimeError, "Prepare this batch first"):
                    simulation.execute(client, plan, path, phase="mutate")
                fixture.fail_after = "POST"
                with self.assertRaises(RuntimeError):
                    simulation.execute(client, plan, path)
                prepared = simulation.execute(client, plan, path)
                self.assertTrue(prepared["prepared"])
                old_name = plan["renames"][0]["old"][1]
                old_id = fixture.objects["tables/" + old_name]["table_id"]
                fixture.fail_after = "DELETE"
                with self.assertRaises(RuntimeError):
                    simulation.execute(client, plan, path, phase="mutate")
                result = simulation.execute(client, plan, path, phase="mutate")
                self.assertTrue(result["complete"])
                new_name = plan["renames"][0]["new"][1]
                self.assertNotEqual(
                    old_id, fixture.objects["tables/" + new_name]["table_id"]
                )
                writes = list(fixture.writes)
                simulation.execute(client, plan, path)
                self.assertEqual(writes, fixture.writes)
                completed.append((plan, path))
            with self.assertRaisesRegex(RuntimeError, "configuration differs"):
                simulation.execute(client, completed[1][0], completed[0][1])
            self.assertTrue(
                all(
                    "_scale01" in name or "_scale02" in name
                    for _, name in fixture.writes
                )
            )
            self.assertEqual(len(list(root.rglob("*.csv"))), 20)

    def test_cross_replica_targets_fail_before_io(self):
        # A suffix match alone cannot authorize another replica's mutation or CSV path.
        with FixtureServer() as fixture, tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = simulation.make_plan(
                1, "replica01", root, SMALL_BASELINE, "_scale01"
            )
            second = simulation.make_plan(
                1, "replica02", root, SMALL_BASELINE, "_scale02"
            )
            for kind in ["removal", "replacement", "csv", "catalog"]:
                bad = copy.deepcopy(first)
                if kind == "removal":
                    bad["removals"][0] = second["removals"][0]
                elif kind == "replacement":
                    bad["renames"][0]["new"] = second["renames"][0]["new"]
                elif kind == "csv":
                    bad["objects"][-1][2]["storage_location"] = second["objects"][-1][
                        2
                    ]["storage_location"]
                else:
                    bad["objects"][0] = second["objects"][0]
                with self.assertRaisesRegex(RuntimeError, "Cross-replica"):
                    simulation.execute(
                        simulation.Client(fixture.url), bad, root / "journal.json"
                    )
                self.assertEqual(fixture.writes, [])
                self.assertEqual(list(root.iterdir()), [])

    def test_changed_provider_identity_is_not_deleted(self):
        # Recreated registrations veto destructive work even after a valid prepare receipt.
        with FixtureServer() as fixture, tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan = simulation.make_plan(
                1, "replica01", root, SMALL_BASELINE, "_scale01"
            )
            path = root / "journal.json"
            client = simulation.Client(fixture.url)
            simulation.execute(client, plan, path)
            fixture.objects["tables/" + plan["renames"][0]["old"][1]]["table_id"] = (
                "recreated"
            )
            writes = list(fixture.writes)
            with self.assertRaisesRegex(RuntimeError, "Identity or metadata changed"):
                simulation.execute(client, plan, path, phase="mutate")
            self.assertFalse(
                any(method == "DELETE" for method, _ in fixture.writes[len(writes) :])
            )

    def test_cli_suffix_and_invalid_names(self):
        # All five entry points preview the suffixed baseline without network or file writes.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for batch in range(1, 6):
                args = [
                    sys.executable,
                    f"simulate_batch_{batch:02d}.py",
                    "--catalog-suffix",
                    "_scale01",
                    "--simulation-id",
                    "replica01",
                    "--data-root",
                    str(root / "absent"),
                    "--state-dir",
                    str(root / "state"),
                    "--url",
                    "http://127.0.0.1:1",
                    "--json",
                ]
                result = subprocess.run(
                    args, capture_output=True, text=True, timeout=30
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                plan = json.loads(result.stdout)
                self.assertEqual(plan["catalog_suffix"], "_scale01")
                self.assertEqual(
                    plan["sizes"]["before"],
                    simulation.size_for_batch(
                        batch, {"catalogs": 100, "schemas": 1220, "tables": 5700}
                    )["before"],
                )
            for suffix in ["../other", "é", "bad-name"]:
                with self.assertRaises(ValueError):
                    simulation.make_plan(1, "replica01", root, SMALL_BASELINE, suffix)
            self.assertEqual(list(root.iterdir()), [])


if __name__ == "__main__":
    # This gate never contacts or mutates the live Unity Catalog.
    unittest.main()
