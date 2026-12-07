"""Keep the source export guard scoped to distributable artifacts."""

import runpy
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "check-source-export.py"
SOURCE_EXPORT = runpy.run_path(str(SCRIPT))
CHECK = SOURCE_EXPORT["exclusions"]


class SourceExportTests(unittest.TestCase):
    def setUp(self) -> None:
        # Use a disposable export without application credentials or installed dependencies.
        evidence = SCRIPT.parents[1] / "test-results" / "source-export-tests"
        evidence.mkdir(parents=True, exist_ok=True)
        self.addCleanup(
            (temporary := tempfile.TemporaryDirectory(dir=evidence)).cleanup
        )
        self.root = Path(temporary.name)

    def put(self, name: str, data: bytes = b"sample") -> None:
        # Create representative export paths without building packages or copying real data.
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def test_retains_lockfiles_scripts_and_documentation_assets(self) -> None:
        for path in (
            "server/.env.example",
            "deploy/docker/.env.example",
            "server/uv.lock",
            "client/package-lock.json",
            "docs/design/logo.svg",
            "models/.gitkeep",
            "scripts/setup.sh",
            "test_unity_catalog/image/Dockerfile",
            "server/app/assets/models/example.py",
        ):
            self.put(path)
        self.put("docs/screenshots/example.png", b"\x89PNG\r\n\x1a\n")
        self.assertEqual(CHECK(self.root), [])

    def test_refuses_local_configuration_and_sidecars(self) -> None:
        # A reviewed copy can contain ignored files even when git archive would omit them.
        paths = {
            "server/.env",
            "deploy/docker/.env.production",
            "client/.npmrc",
            "server/uv.toml",
            "docs/.DS_Store",
            "docs/diagram.png:Zone.Identifier",
            "docs/diagram.png:sec.endpointdlp",
        }
        for path in paths:
            self.put(path)
        self.put(".playwright-cli/trace.yml")
        self.assertEqual(
            {path for path, _ in CHECK(self.root)}, paths | {".playwright-cli"}
        )

    def test_requires_lockfiles_in_the_exact_export(self) -> None:
        # A fresh Git root must retain the inputs that make dependency installation reproducible.
        self.put("LICENSE")
        for path in (
            "package-lock.json",
            "client/package-lock.json",
            "demo/requirements.lock.txt",
        ):
            self.put(path)
        output = StringIO()
        with patch("sys.argv", [str(SCRIPT), str(self.root)]), redirect_stderr(output):
            self.assertEqual(SOURCE_EXPORT["main"](), 1)
        self.assertIn("server/uv.lock", output.getvalue())

        self.put("server/uv.lock")
        with (
            patch("sys.argv", [str(SCRIPT), str(self.root)]),
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(SOURCE_EXPORT["main"](), 0)

    def test_finds_generated_paths_and_renamed_artifacts(self) -> None:
        for path in (
            "client/dist/index.html",
            "server/.venv/pyvenv.cfg",
            "models/private/config.json",
            "client/assets/engine.wasm",
            "test_unity_catalog/engine.jar",
            "bundled/client.whl",
            "native/driver.so.1",
            "compiled/ui.min.js",
        ):
            self.put(path)
        self.put("native/readme.txt", b"\x7fELF")
        self.put("archives/payload.txt", b"PK\x03\x04")
        self.put("archives/image.data", b"\0" * 257 + b"ustar")
        self.put(
            "assets/tokenizer.txt", b"version https://git-lfs.github.com/spec/v1\n"
        )
        self.assertEqual(
            {path for path, _ in CHECK(self.root)},
            {
                "archives/image.data",
                "archives/payload.txt",
                "assets/tokenizer.txt",
                "bundled/client.whl",
                "client/assets/engine.wasm",
                "client/dist",
                "compiled/ui.min.js",
                "models/private",
                "native/driver.so.1",
                "native/readme.txt",
                "server/.venv",
                "test_unity_catalog/engine.jar",
            },
        )

    def test_refuses_links_including_links_to_directories(self) -> None:
        self.put("source/file.py")
        (self.root / "linked.py").symlink_to(self.root / "source/file.py")
        (self.root / "linked-dir").symlink_to(
            self.root / "source", target_is_directory=True
        )
        self.assertEqual(
            {path for path, _ in CHECK(self.root)}, {"linked.py", "linked-dir"}
        )
