#!/usr/bin/env python3
"""Reject local configuration and generated artifacts from a source release."""

import argparse
import os
import stat
import sys
from pathlib import Path

GENERATED_DIRECTORIES = {
    ".git",
    ".playwright-cli",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "playwright-report",
    "target",
    "test-results",
    "unity-volumes",
}
LOCAL_CONFIGURATION = {".npmrc", "uv.toml", ".ds_store"}
REQUIRED_LOCKFILES = (
    "package-lock.json",
    "client/package-lock.json",
    "server/uv.lock",
    "demo/requirements.lock.txt",
)
ARTIFACT_SUFFIXES = {
    ".7z",
    ".a",
    ".appimage",
    ".bin",
    ".bz2",
    ".class",
    ".deb",
    ".dll",
    ".dmg",
    ".dylib",
    ".exe",
    ".gguf",
    ".gz",
    ".img",
    ".jar",
    ".msi",
    ".o",
    ".onnx",
    ".pkl",
    ".pt",
    ".pth",
    ".pyc",
    ".pyd",
    ".pyo",
    ".rpm",
    ".safetensors",
    ".so",
    ".tar",
    ".tgz",
    ".wasm",
    ".whl",
    ".xpi",
    ".xz",
    ".zip",
    ".zst",
}
BINARY_SIGNATURES = (
    b"\x7fELF",
    b"MZ",
    b"\x00asm",
    b"\xca\xfe\xba\xbe",
    b"\xbe\xba\xfe\xca",
    b"\xca\xfe\xba\xbf",
    b"\xbf\xba\xfe\xca",
    b"\xcf\xfa\xed\xfe",
    b"\xfe\xed\xfa\xcf",
    b"\xce\xfa\xed\xfe",
    b"\xfe\xed\xfa\xce",
    b"PK\x03\x04",
    b"PK\x05\x06",
    b"\x1f\x8b",
    b"\xfd7zXZ\x00",
    b"7z\xbc\xaf\x27\x1c",
    b"GGUF",
    b"!<arch>\n",
    b"version https://git-lfs.github.com/spec/v1\n",
)


def exclusions(root: Path) -> list[tuple[str, str]]:
    # Work from the exact unpacked selection, including hidden files and directories.
    def fail_on_walk_error(error: OSError) -> None:
        raise error

    findings = []
    for folder, directories, filenames in os.walk(root, onerror=fail_on_walk_error):
        for name in sorted(directories + filenames):
            path = Path(folder) / name
            relative = path.relative_to(root)
            mode = path.lstat().st_mode
            lower = name.lower()
            if stat.S_ISLNK(mode):
                reason = "symbolic link needs export review"
            elif lower in LOCAL_CONFIGURATION or (
                (lower == ".env" or lower.startswith(".env."))
                and name != ".env.example"
            ):
                reason = "local configuration or OS metadata"
            elif lower.endswith(("zone.identifier", ":sec.endpointdlp")):
                reason = "OS or endpoint-protection sidecar"
            elif name == ".git" or (
                stat.S_ISDIR(mode) and lower in GENERATED_DIRECTORIES
            ):
                reason = "generated or repository directory"
            elif (
                relative.parts[0] == "models"
                and relative.as_posix() != "models/.gitkeep"
                and len(relative.parts) > 1
            ):
                reason = "local model storage"
            elif stat.S_ISDIR(mode):
                continue
            elif not stat.S_ISREG(mode):
                reason = "special file"
            elif (
                path.suffix.lower() in ARTIFACT_SUFFIXES
                or ".so." in lower
                or lower.endswith((".min.js", ".min.css"))
            ):
                reason = "archive, build output, native library or model file"
            else:
                with path.open("rb") as source:
                    header = source.read(264)
                if not (
                    header.startswith(BINARY_SIGNATURES) or header[257:262] == b"ustar"
                ):
                    continue
                reason = "binary, archive or Git LFS signature"
            findings.append((relative.as_posix(), reason))
            if name in directories:
                directories.remove(name)
    return sorted(findings)


def main() -> int:
    # A missing or unreadable export cannot produce a passing receipt.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export_dir", type=Path)
    root = parser.parse_args().export_dir
    if not root.is_dir() or root.is_symlink() or not (root / "LICENSE").is_file():
        parser.error("pass an unpacked source export containing the project LICENSE")
    try:
        findings = exclusions(root)
        findings.extend(
            (name, "required dependency lockfile is missing")
            for name in REQUIRED_LOCKFILES
            if not (root / name).is_file()
        )
    except OSError as error:
        print(f"Cannot inspect source export: {error}", file=sys.stderr)
        return 2
    for path, reason in findings:
        print(f"{path!r}: {reason}", file=sys.stderr)
    if findings:
        return 1
    print(
        "Source export contains no blocked configuration, artifact paths or signatures."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
