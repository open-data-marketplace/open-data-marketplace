"""Regression cases for public-coordinate inventory and fail-closed advisory review."""

import io
import json
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "review-source-dependencies.py"
REVIEW = runpy.run_path(str(SCRIPT))


class SourceDependencyReviewTests(unittest.TestCase):
    def setUp(self):
        # Keep test inputs isolated and independent of any installed package cache.
        evidence = SCRIPT.parents[1] / "test-results" / "supply-chain-evidence"
        evidence.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=evidence)
        self.addCleanup(temporary.cleanup)
        self.lock = Path(temporary.name) / "lock"

    def test_scoped_npm_coordinates_and_private_sources(self):
        # Lock aliases and nonpublic artifacts must never turn into outgoing queries.
        package = {
            "version": "1.0.0",
            "resolved": "https://registry.npmjs.org/@example/library/-/library-1.0.0.tgz",
            "integrity": "sha512-test",
        }
        for registry, allowed in (
            ("registry.npmjs.org", True),
            ("private.example", False),
        ):
            self.lock.write_text(
                json.dumps(
                    {
                        "packages": {
                            "": {},
                            "node_modules/@example/library": {
                                **package,
                                "resolved": package["resolved"].replace(
                                    "registry.npmjs.org", registry
                                ),
                            },
                        }
                    }
                )
            )
            if allowed:
                self.assertEqual(
                    REVIEW["npm_dependencies"](self.lock),
                    {("npm", "@example/library", "1.0.0")},
                )
            else:
                with self.assertRaises(ValueError):
                    REVIEW["npm_dependencies"](self.lock)

    def test_uv_inventories_public_and_cpu_wheels(self):
        # The Linux Torch wheel uses a specific public index. Other sources require review.
        lock = """
[[package]]
name = "fixture"
version = "1.0"
source = { registry = "https://pypi.org/simple" }
[[package]]
name = "torch"
version = "2.0+cpu"
source = { registry = "https://download.pytorch.org/whl/cpu" }
"""
        self.lock.write_text(lock)
        self.assertEqual(
            REVIEW["server_dependencies"](self.lock),
            {("PyPI", "fixture", "1.0"), ("PyPI", "torch", "2.0+cpu")},
        )
        self.lock.write_text(lock.replace('name = "torch"', 'name = "unreviewed"'))
        with self.assertRaises(ValueError):
            REVIEW["server_dependencies"](self.lock)

    def test_demo_requires_hashes_and_rejects_index_overrides(self):
        # A recorded demo package must have an exact version and SHA-256 lock.
        pin = 'fixture==1.0.0 ; python_version >= "3.12" \\\n'
        locked = pin + "    --hash=sha256:" + "a" * 64 + "\n"
        self.lock.write_text(locked)
        self.assertEqual(
            REVIEW["demo_dependencies"](self.lock), {("PyPI", "fixture", "1.0.0")}
        )
        for invalid in (pin, "--index-url https://private.example\n" + locked):
            self.lock.write_text(invalid)
            with self.assertRaises(ValueError):
                REVIEW["demo_dependencies"](self.lock)

    def test_advisory_matches_and_incomplete_batches(self):
        # Empty results qualify only after every coordinate receives a complete response.
        check = REVIEW["check_osv"]
        for payload, expected in (
            ({"results": [{}]}, []),
            ({"results": [{"vulns": [{"id": "TEST-123"}]}]}, ["TEST-123"]),
            ({"results": []}, None),
            ({"results": [{"next_page_token": "continue"}]}, None),
        ):
            with (
                self.subTest(payload=payload),
                patch.dict(
                    check.__globals__,
                    {
                        "urlopen": lambda *args, body=payload, **kwargs: io.BytesIO(
                            json.dumps(body).encode()
                        )
                    },
                ),
            ):
                if expected is None:
                    with self.assertRaises(ValueError):
                        check([("PyPI", "fixture", "1.0.0")])
                else:
                    matches = check([("PyPI", "fixture", "1.0.0")])
                    self.assertEqual(
                        [
                            identifier
                            for hit in matches
                            for identifier in hit["advisories"]
                        ],
                        expected,
                    )
