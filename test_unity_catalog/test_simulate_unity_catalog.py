"""Controlled HTTP regression tests for isolated scan-simulation batches."""

import copy
import fcntl
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import simulate_unity_catalog as simulation

SMALL_BASELINE = {"catalogs": 10, "schemas": 20, "tables": 100}


class FixtureServer:
    # This disposable server exercises real HTTP create/delete and uncertain responses.
    def __init__(self):
        self.objects = {}
        self.writes = []
        self.fail_after: str | None = None
        self.fail_get = False
        self.repeated_token = False
        self.replace_after_rename = False
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                # Provider traffic must not obscure regression assertions.
                pass

            def respond(self, code, value):
                # Keep provider payloads explicit, including sanitized-error fixtures.
                self.send_response(code)
                self.end_headers()
                self.wfile.write(json.dumps(value).encode())

            def do_GET(self):
                # Support both object lookups and parent-scoped paginated inventory.
                path = urlsplit(self.path)
                key = unquote(path.path).removeprefix("/api/2.1/unity-catalog/")
                if fixture.fail_get:
                    self.respond(403, {"secret": "MUST_NOT_LEAK"})
                elif "/" in key:
                    value = fixture.objects.get(key)
                    self.respond(404 if value is None else 200, value)
                else:
                    parents = parse_qs(path.query)
                    items = [
                        value
                        for name, value in fixture.objects.items()
                        if name.startswith(key + "/")
                        and all(
                            value.get(parent) == parents[parent][0]
                            for parent in ("catalog_name", "schema_name")
                            if parent in parents
                        )
                    ]
                    result: dict[str, object] = {key: items}
                    if fixture.repeated_token:
                        result["next_page_token"] = "repeated"
                    self.respond(200, result)

            def do_POST(self):
                # Allocate new provider IDs even when a deleted name is reused.
                payload = json.loads(
                    self.rfile.read(int(self.headers["Content-Length"]))
                )
                kind = self.path.rsplit("/", 1)[1]
                name = ".".join(
                    payload[field]
                    for field in ("catalog_name", "schema_name", "name")
                    if field in payload
                )
                key = f"{kind}/{name}"
                if key in fixture.objects:
                    self.respond(409, {})
                    return
                field = {
                    "catalogs": "id",
                    "schemas": "schema_id",
                    "tables": "table_id",
                }[kind]
                payload[field] = str(uuid.uuid4())
                fixture.objects[key] = payload
                fixture.writes.append(("POST", key))
                if (
                    fixture.replace_after_rename
                    and payload.get("properties", {}).get("demo.simulation.change")
                    == "replacement_rename"
                ):
                    original = payload["properties"]["demo.simulation.original_name"]
                    fixture.objects["tables/" + original]["table_id"] = str(
                        uuid.uuid4()
                    )
                if fixture.fail_after == "POST":
                    fixture.fail_after = None
                    self.respond(503, {"secret": "MUST_NOT_LEAK"})
                    return
                self.respond(200, payload)

            def do_DELETE(self):
                # Simulate a successful deletion whose response may be lost.
                key = unquote(self.path).removeprefix("/api/2.1/unity-catalog/")
                if key not in fixture.objects:
                    self.respond(404, {})
                    return
                del fixture.objects[key]
                fixture.writes.append(("DELETE", key))
                if fixture.fail_after == "DELETE":
                    fixture.fail_after = None
                    self.respond(503, {"secret": "MUST_NOT_LEAK"})
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"200 OK")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.url = f"http://127.0.0.1:{self.server.server_port}/api/2.1/unity-catalog"

    def __enter__(self):
        # Confine fixture state to one test and one loopback server.
        self.thread.start()
        return self

    def __exit__(self, *_args):
        # Always release the test listener, including after a failed assertion.
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


class SimulationTests(unittest.TestCase):
    def test_all_five_plans_and_growth(self):
        # Assert rounded compounding growth and disjoint changes without touching the base seed.
        baseline = {"catalogs": 100, "schemas": 1220, "tables": 5700}
        before = baseline
        seen = set()
        for batch in range(1, 6):
            plan = simulation.make_plan(
                batch, "test", Path("/tmp/uc-simulation"), baseline
            )
            self.assertEqual(plan["sizes"]["before"], before)
            self.assertEqual(simulation.counts(plan["objects"]), plan["sizes"]["added"])
            names = {(kind, name) for kind, name, _ in plan["objects"]}
            self.assertEqual(len(names), len(plan["objects"]))
            self.assertFalse(names & seen)
            seen.update(names)
            rename_names = {entry["old"][1] for entry in plan["renames"]}
            removal_names = {entry[1] for entry in plan["removals"]}
            self.assertFalse(rename_names & removal_names)
            self.assertEqual(len(rename_names), plan["sizes"]["renamed_tables"])
            self.assertEqual(len(removal_names), plan["sizes"]["removed_tables"])
            for kind, name, payload in plan["objects"]:
                self.assertEqual(
                    payload["properties"]["demo.seed"], simulation.SIMULATION_SEED
                )
                self.assertIn("_sim_test_", name)
                if kind == "schemas":
                    self.assertIn(("catalogs", payload["catalog_name"]), names)
                if kind == "tables":
                    self.assertIn(
                        (
                            "schemas",
                            f"{payload['catalog_name']}.{payload['schema_name']}",
                        ),
                        names,
                    )
                    self.assertEqual(
                        len(payload["columns"]),
                        len({column["name"] for column in payload["columns"]}),
                    )
            before = plan["sizes"]["after"]
        self.assertEqual(before, {"catalogs": 163, "schemas": 1967, "tables": 8771})

    def test_offline_entry_points(self):
        # Every public script previews without contacting the network or creating files.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for batch in range(1, 6):
                result = subprocess.run(
                    [
                        sys.executable,
                        f"simulate_batch_{batch:02d}.py",
                        "--url",
                        "http://127.0.0.1:1",
                        "--data-root",
                        str(root / "absent"),
                        "--state-dir",
                        str(root / "state"),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"batch {batch}", result.stdout)
                self.assertIn("Dry run only", result.stdout)
            self.assertEqual(list(root.iterdir()), [])

    def run_small_batch(self, fixture, root):
        # Keep execution tests small while exercising the same plan, journal and REST path.
        plan = simulation.make_plan(1, "test", root, SMALL_BASELINE)
        path = root / "journal.json"
        simulation.execute(simulation.Client(fixture.url), plan, path)
        journal = simulation.execute(
            simulation.Client(fixture.url), plan, path, phase="mutate"
        )
        return plan, path, journal

    def test_prepare_pause_and_mutation_order(self):
        # Keep originals visible for a Marketplace scan before changing their identities.
        with FixtureServer() as fixture, tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan = simulation.make_plan(1, "test", root, SMALL_BASELINE)
            path = root / "journal.json"
            client = simulation.Client(fixture.url)
            with self.assertRaisesRegex(RuntimeError, "Prepare this batch first"):
                simulation.execute(client, plan, path, phase="mutate")
            self.assertEqual(fixture.writes, [])
            journal = simulation.execute(client, plan, path)
            self.assertTrue(journal["prepared"])
            self.assertFalse(journal["complete"])
            self.assertEqual(len(fixture.objects), 13)
            self.assertFalse(any(method == "DELETE" for method, _ in fixture.writes))
            writes = list(fixture.writes)
            simulation.execute(client, plan, path)
            self.assertEqual(writes, fixture.writes)
            journal = simulation.execute(client, plan, path, phase="mutate")
            self.assertTrue(journal["complete"])

    def test_create_replace_remove_repeat_and_resume_contract(self):
        # Replacements get distinct identities; complete reruns perform no writes.
        with FixtureServer() as fixture, tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan, path, journal = self.run_small_batch(fixture, root)
            self.assertTrue(journal["complete"])
            self.assertEqual(
                journal["surviving_batch_objects"],
                {"catalogs": 1, "schemas": 2, "tables": 9},
            )
            old = plan["renames"][0]["old"][1]
            new = plan["renames"][0]["new"][1]
            self.assertNotEqual(
                journal["operations"]["create:tables:" + old]["provider_id"],
                fixture.objects["tables/" + new]["table_id"],
            )
            self.assertNotIn("tables/" + old, fixture.objects)
            writes = list(fixture.writes)
            simulation.execute(simulation.Client(fixture.url), plan, path)
            self.assertEqual(writes, fixture.writes)
            self.assertEqual(len(list(root.rglob("*.csv"))), 10)
            with self.assertRaisesRegex(RuntimeError, "configuration differs"):
                simulation.execute(simulation.Client(fixture.url), plan, path, rows=6)
            self.assertEqual(writes, fixture.writes)

    def test_resume_uncertain_post_and_delete(self):
        # Lost responses cannot recreate a renamed original or delete a reused identity.
        for method in ("POST", "DELETE"):
            with (
                self.subTest(method=method),
                FixtureServer() as fixture,
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                plan = simulation.make_plan(1, "test", root, SMALL_BASELINE)
                path = root / "journal.json"
                if method == "DELETE":
                    simulation.execute(simulation.Client(fixture.url), plan, path)
                fixture.fail_after = method
                phase = "mutate" if method == "DELETE" else "prepare"
                with self.assertRaisesRegex(RuntimeError, "HTTP 503") as error:
                    simulation.execute(
                        simulation.Client(fixture.url), plan, path, phase=phase
                    )
                self.assertNotIn("MUST_NOT_LEAK", str(error.exception))
                simulation.execute(
                    simulation.Client(fixture.url), plan, path, phase=phase
                )
                journal = simulation.execute(
                    simulation.Client(fixture.url), plan, path, phase="mutate"
                )
                self.assertTrue(journal["complete"])
                self.assertEqual(
                    len([item for item in fixture.writes if item[0] == "POST"]), 14
                )
                self.assertEqual(
                    len([item for item in fixture.writes if item[0] == "DELETE"]), 2
                )

    def test_reused_identity_blocks_deletion(self):
        # A replacement under the original name must never be deleted as the old object.
        with FixtureServer() as fixture, tempfile.TemporaryDirectory() as directory:
            fixture.replace_after_rename = True
            plan = simulation.make_plan(1, "test", Path(directory), SMALL_BASELINE)
            path = Path(directory) / "journal.json"
            simulation.execute(simulation.Client(fixture.url), plan, path)
            with self.assertRaisesRegex(RuntimeError, "deletion refused"):
                simulation.execute(
                    simulation.Client(fixture.url), plan, path, phase="mutate"
                )
            self.assertFalse(any(method == "DELETE" for method, _ in fixture.writes))

    def test_collision_preflight_and_complete_drift(self):
        # Ownership markers alone cannot authorize adopting an object absent from this journal.
        with FixtureServer() as fixture, tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan = simulation.make_plan(1, "test", root, SMALL_BASELINE)
            kind, name, payload = plan["objects"][-1]
            fixture.objects[f"{kind}/{name}"] = copy.deepcopy(payload)
            with self.assertRaisesRegex(RuntimeError, "Destination collision"):
                simulation.execute(
                    simulation.Client(fixture.url), plan, root / "journal.json"
                )
            self.assertEqual(fixture.writes, [])
            self.assertEqual(list(root.iterdir()), [])
            fixture.objects.clear()
            _, path, _ = self.run_small_batch(fixture, root)
            fixture.objects["tables/" + plan["renames"][0]["new"][1]]["table_id"] = (
                "different-identity"
            )
            before = list(fixture.writes)
            with self.assertRaisesRegex(RuntimeError, "identity differs"):
                simulation.execute(simulation.Client(fixture.url), plan, path)
            self.assertEqual(fixture.writes, before)

    def test_pagination_and_sanitized_failures(self):
        # Inventory failures never imply an empty complete baseline.
        with FixtureServer() as fixture:
            client = simulation.Client(fixture.url)
            fixture.repeated_token = True
            with self.assertRaisesRegex(RuntimeError, "Repeated pagination"):
                client.listing("catalogs")
            fixture.fail_get = True
            with self.assertRaisesRegex(RuntimeError, "HTTP 403") as error:
                client.listing("catalogs")
            self.assertNotIn("MUST_NOT_LEAK", str(error.exception))
            self.assertEqual(fixture.writes, [])

    def test_baseline_and_predecessor_required(self):
        # Missing base data or an earlier batch must fail before any source mutation.
        with FixtureServer() as fixture, tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RuntimeError, "base seed is incomplete"):
                simulation.check_baseline(
                    simulation.Client(fixture.url), [("catalogs", "missing", {})]
                )
            result = subprocess.run(
                [
                    sys.executable,
                    "simulate_batch_02.py",
                    "--apply",
                    "--url",
                    fixture.url,
                    "--state-dir",
                    directory,
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Batch 1 must finish first", result.stderr)
            self.assertEqual(fixture.writes, [])

    def test_parallel_local_batch_is_rejected(self):
        # Separate Python processes sharing a run cannot overlap mutation rights.
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "demo"
            state.mkdir()
            with (state / "simulation.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                result = subprocess.run(
                    [
                        sys.executable,
                        "simulate_batch_01.py",
                        "--apply",
                        "--state-dir",
                        directory,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Another simulation batch is running", result.stderr)


if __name__ == "__main__":
    # Running this file never contacts the real Unity Catalog or modifies demo objects.
    unittest.main()
