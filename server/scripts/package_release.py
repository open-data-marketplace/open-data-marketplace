"""Assemble runtime wheels from uv.lock, without a second dependency resolution."""

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

PROJECT = Path(__file__).resolve().parents[1]
PACKAGES = Path(".python_packages/lib/site-packages")


def dependency_manifest(root: Path, extras: list[str]) -> dict[str, object]:
    # Record installed runtime versions without timestamps, credentials or build paths.
    packages = sorted(
        (
            {
                "name": re.sub(r"[-_.]+", "-", distribution.metadata["Name"]).lower(),
                "version": distribution.version,
            }
            for distribution in importlib.metadata.distributions(
                path=[str(root / PACKAGES)]
            )
        ),
        key=lambda package: package["name"],
    )
    return {
        "lock_sha256": hashlib.sha256((root / "uv.lock").read_bytes()).hexdigest(),
        "python": platform.python_version(),
        "implementation": sys.implementation.name,
        "platform": sys.platform,
        "machine": platform.machine(),
        "extras": sorted(set(extras)),
        "packages": packages,
    }


def build(output: Path, extras: list[str], index_url: str | None = None) -> None:
    # Refuse replacement of staged artifacts and keep partial installations private.
    output = output.resolve()
    if output.exists():
        raise ValueError("Output already exists; choose a new artifact directory.")
    if os.environ.get("UV_INSECURE_HOST"):
        raise ValueError(
            "Remove UV_INSECURE_HOST; package TLS verification must remain enabled."
        )
    if index_url:
        index = urlsplit(index_url)
        if (
            index.scheme != "https"
            or not index.hostname
            or index.username is not None
            or index.password is not None
            or index.query
            or index.fragment
        ):
            raise ValueError(
                "Use an HTTPS mirror URL without credentials, query or fragment."
            )
    uv = shutil.which("uv")
    if uv is None:
        raise ValueError("Install uv and make it available on PATH.")
    output.parent.mkdir(parents=True, exist_ok=True)
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("UV_INDEX")
        and key not in {"UV_DEFAULT_INDEX", "UV_EXTRA_INDEX_URL", "UV_FIND_LINKS"}
    }
    # Use established system trust; an explicitly configured SSL_CERT_FILE is retained.
    environment.setdefault("UV_NATIVE_TLS", "true")
    with TemporaryDirectory(
        prefix="marketplace-release-", dir=output.parent
    ) as temporary:
        root = Path(temporary) / "artifact"
        root.mkdir()
        # Operators supply private trust material outside the release artifact.
        for folder in ("app", "migrations", "scripts"):
            shutil.copytree(
                PROJECT / folder,
                root / folder,
                ignore=shutil.ignore_patterns(
                    "__pycache__", "*.pyc", ".env*", ".certificates"
                ),
            )
        for filename in ("alembic.ini", "pyproject.toml", "uv.lock", "README.md"):
            shutil.copy2(PROJECT / filename, root / filename)

        # Export exact versions, markers, wheel URLs and hashes, including explicit CPU sources.
        exported = root / (
            "runtime-requirements.txt" if index_url else "pylock.runtime.toml"
        )
        export = [
            uv,
            "export",
            "--locked",
            "--offline",
            "--no-config",
            "--python",
            sys.executable,
            "--no-python-downloads",
            "--default-index",
            "https://pypi.org/simple",
            "--no-default-groups",
            "--no-emit-project",
            "--no-header",
            "--no-annotate",
            "--format",
            "requirements-txt" if index_url else "pylock.toml",
            "--output-file",
            str(exported),
        ]
        for extra in sorted(set(extras)):
            export.extend(["--extra", extra])
        subprocess.run(
            export, cwd=root, env=environment, check=True, stdout=subprocess.DEVNULL
        )
        sync = [
            uv,
            "pip",
            "sync",
            "--no-config",
            "--python",
            sys.executable,
            "--target",
            str(root / PACKAGES),
            "--require-hashes",
            "--strict",
            "--only-binary",
            ":all:",
        ]
        if index_url:
            # An approved mirror must supply the SAME wheel hashes, including Linux CPU Torch.
            for key in ("UV_INDEX_CORPORATE_USERNAME", "UV_INDEX_CORPORATE_PASSWORD"):
                if key in os.environ:
                    environment[key] = os.environ[key]
            sync.extend(["--default-index", f"corporate={index_url}"])
        sync.append(str(exported))
        subprocess.run(sync, cwd=root, env=environment, check=True)
        (root / "dependency-manifest.json").write_text(
            json.dumps(dependency_manifest(root, extras), indent=2, sort_keys=True)
            + "\n"
        )
        # Check application/OpenAPI and all migration imports with only artifact dependencies.
        subprocess.run(
            [sys.executable, str(PROJECT / "scripts/validate_release.py"), str(root)],
            check=True,
        )
        root.rename(output)
    print(f"Artifact assembled: {output}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--extra", action="append", default=[])
    parser.add_argument(
        "--index-url", help="Approved HTTPS mirror; credentials remain in environment."
    )
    arguments = parser.parse_args()
    try:
        build(arguments.output, arguments.extra, arguments.index_url)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Artifact assembly failed: {error}\n")
    except subprocess.CalledProcessError:
        parser.exit(
            1, "Artifact assembly failed; no completed artifact was published.\n"
        )


if __name__ == "__main__":
    main()
