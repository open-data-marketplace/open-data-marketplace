#!/usr/bin/env python3
"""Inventory release locks and check exact public package coordinates against OSV."""

import argparse
import hashlib
import json
import re
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

OSV = "https://api.osv.dev/v1/querybatch"
SOURCE_INPUTS = (
    "package.json",
    "package-lock.json",
    "client/package.json",
    "client/package-lock.json",
    "server/pyproject.toml",
    "server/uv.lock",
    "demo/requirements.txt",
    "demo/requirements.lock.txt",
)
PYTHON_REGISTRY = "https://pypi.org/simple"
TORCH_REGISTRY = "https://download.pytorch.org/whl/cpu"
DEMO_PIN = re.compile(
    r"([a-z0-9][a-z0-9._-]*)==([0-9][a-z0-9.+!-]*)(?:\s*;[^\\]*)?\s*\\"
)
NPM_NAME = re.compile(r"(?:@[a-z0-9._-]+/)?[a-z0-9._-]+", re.IGNORECASE)
PYPI_NAME = re.compile(r"[a-z0-9][a-z0-9._-]*", re.IGNORECASE)
EXACT_VERSION = re.compile(r"[0-9][a-z0-9!+.-]*", re.IGNORECASE)
DEMO_HASH = re.compile(r"--hash=sha256:[a-f0-9]{64}(?:\s*\\)?")
Coordinate = tuple[str, str, str]


def npm_dependencies(lock: Path) -> set[Coordinate]:
    # Accept only integrity-checked npm registry coordinates. Private sources stay local.
    packages = json.loads(lock.read_text())["packages"]
    coordinates = set()
    for location, package in packages.items():
        if not location:
            continue
        name = location.rsplit("node_modules/", 1)[-1]
        artifact = urlsplit(package["resolved"])
        if (
            not location.startswith("node_modules/")
            or not NPM_NAME.fullmatch(name)
            or not EXACT_VERSION.fullmatch(package["version"])
            or package.get("name", name) != name
            or artifact.scheme != "https"
            or artifact.netloc != "registry.npmjs.org"
            or not artifact.path.startswith(f"/{name}/-/")
            or not package.get("integrity")
        ):
            raise ValueError(
                f"{lock.name} includes a dependency outside the audited registry layout"
            )
        coordinates.add(("npm", name, package["version"]))
    return coordinates


def server_dependencies(lock: Path) -> set[Coordinate]:
    # Include every exact locked version so optional platform alternatives remain visible.
    coordinates = set()
    for package in tomllib.loads(lock.read_text())["package"]:
        source = package["source"]
        if source == {"virtual": "."}:
            continue
        registry = source.get("registry")
        name, version = package["name"], package["version"]
        if registry != PYTHON_REGISTRY and not (
            name == "torch" and registry == TORCH_REGISTRY
        ):
            raise ValueError(
                f"{lock.name} includes a dependency from an unaudited source"
            )
        if not PYPI_NAME.fullmatch(name) or not EXACT_VERSION.fullmatch(version):
            raise ValueError(f"{lock.name} contains an invalid package coordinate")
        coordinates.add(("PyPI", name, version))
    return coordinates


def demo_dependencies(lock: Path) -> set[Coordinate]:
    # Reject index directives, unhashed requirements and unrecognized lines instead of silently skipping them.
    coordinates = set()
    pending: Coordinate | None = None
    for line in lock.read_text().splitlines():
        content = line.strip()
        if not content or content.startswith("#"):
            continue
        if pending is None and (pin := DEMO_PIN.fullmatch(content)):
            pending = ("PyPI", *pin.groups())
        elif pending and DEMO_HASH.fullmatch(content):
            if not content.endswith("\\"):
                coordinates.add(pending)
                pending = None
        else:
            raise ValueError(
                f"{lock.name} requires exact, SHA-256-locked public PyPI packages"
            )
    if pending or not coordinates:
        raise ValueError(f"{lock.name} contains an incomplete dependency lock")
    return coordinates


def check_osv(coordinates: list[Coordinate]) -> list[dict]:
    # Send only public ecosystem, distribution name and exact version. Fail on partial coverage.
    matches = []
    for offset in range(0, len(coordinates), 75):
        group = coordinates[offset : offset + 75]
        queries = [
            {"package": {"ecosystem": ecosystem, "name": name}, "version": version}
            for ecosystem, name, version in group
        ]
        request = Request(
            OSV,
            json.dumps({"queries": queries}).encode(),
            {"Content-Type": "application/json"},
        )
        with urlopen(request, timeout=30) as response:
            results = json.load(response)["results"]
        if not isinstance(results, list) or len(results) != len(group):
            raise ValueError("Incomplete OSV batch response")
        for (ecosystem, name, version), result in zip(group, results, strict=True):
            if (
                not isinstance(result, dict)
                or result.keys() - {"vulns", "next_page_token"}
                or result.get("next_page_token")
            ):
                raise ValueError("Incomplete or unexpected OSV result")
            vulnerabilities = result.get("vulns", [])
            if not isinstance(vulnerabilities, list):
                raise TypeError("Invalid OSV vulnerability list")
            if vulnerabilities:
                matches.append(
                    {
                        "ecosystem": ecosystem,
                        "name": name,
                        "version": version,
                        "advisories": sorted(
                            {record["id"] for record in vulnerabilities}
                        ),
                    }
                )
    return matches


def main() -> int:
    # Produce a dated receipt even when the advisory service cannot complete the review.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source", type=Path, help="exact source export or local checkout"
    )
    parser.add_argument(
        "receipt", type=Path, help="JSON receipt path outside the export"
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="inventory only, without advisory qualification",
    )
    args = parser.parse_args()
    source = args.source
    report = {
        "checked_at": datetime.now(UTC).isoformat(),
        "advisory_source": OSV,
        "status": "incomplete",
    }
    try:
        report["input_sha256"] = {
            name: hashlib.sha256((source / name).read_bytes()).hexdigest()
            for name in SOURCE_INPUTS
        }
        profiles = {
            "workspace_npm": npm_dependencies(source / "package-lock.json"),
            "client_npm": npm_dependencies(source / "client/package-lock.json"),
            "server_uv": server_dependencies(source / "server/uv.lock"),
            "demo_pypi": demo_dependencies(source / "demo/requirements.lock.txt"),
        }
        if not all(profiles[name] for name in ("client_npm", "server_uv")):
            raise ValueError(
                "Client and server locks must contain dependency coordinates"
            )
        coordinates = set().union(*profiles.values())
        report["profiles"] = {name: sorted(values) for name, values in profiles.items()}
        report["unique_coordinates"] = len(coordinates)
        if args.offline:
            report["status"] = "inventory-only"
        else:
            matches = check_osv(sorted(coordinates))
            report["advisory_matches"] = matches
            report["status"] = "review-required" if matches else "no-matches"
    except (OSError, ValueError, KeyError, TypeError) as error:
        report["error_type"] = type(error).__name__
        print(
            f"Source dependency review incomplete ({type(error).__name__})",
            file=sys.stderr,
        )
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(report, indent=2) + "\n")
    print(f"{report['status']}: {report.get('unique_coordinates', 0)} coordinates")
    return 0 if report["status"] in {"no-matches", "inventory-only"} else 1


if __name__ == "__main__":
    sys.exit(main())
