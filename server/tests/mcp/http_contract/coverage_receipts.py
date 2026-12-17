"""Require live MCP execution and authorization receipts for every runtime tool."""

import argparse
import json
import statistics
import xml.etree.ElementTree as ET
from pathlib import Path


def reconcile(paths, output, *, allow_missing_embedding=False):
    # Only a green workflow certifies its recorded business assertions and wire checks.
    inventory = None
    successful = {}
    checked: set[str] = set()
    denied: set[str] = set()
    parity: set[str] = set()
    unavailable: set[str] = set()
    for path in paths:
        for case in ET.parse(path).iter("testcase"):
            if any(
                case.find(tag) is not None for tag in ("failure", "error", "skipped")
            ):
                raise SystemExit(
                    f"Nonpassing acceptance test {case.get('name')} in {path.name}"
                )
            for entry in case.findall("./properties/property"):
                value = entry.attrib["value"]
                match entry.attrib["name"]:
                    case "mcp_inventory":
                        current = json.loads(value)
                        assert inventory is None or inventory == current
                        inventory = current
                    case "mcp_success":
                        name, elapsed, size = value.split(" | ")
                        successful.setdefault(name, []).append(
                            (float(elapsed), int(size))
                        )
                    case "mcp_access":
                        checked.add(value)
                    case "mcp_denial":
                        denied.add(value)
                    case "mcp_rest_parity":
                        parity.add(value)
                    case "mcp_unavailable":
                        unavailable.add(value)
    assert inventory is not None, "Missing live MCP inventory receipt"
    names = {tool["name"] for tool in inventory["tools"]}
    blocked = (
        ({"data_issue_find_similar"} & unavailable) - successful.keys()
        if allow_missing_embedding
        else set()
    )
    for label, recorded in (
        ("validated result", set(successful) | blocked),
        ("discovery and invalid input", checked),
        ("negative authorization", denied),
    ):
        assert names == recorded, (
            f"{label}: missing {sorted(names - recorded)}, unknown {sorted(recorded - names)}"
        )
    lines = [
        "# MCP tool acceptance matrix",
        "",
        "A passing row has authorization and input checks, an authorized HTTP invocation, an output-schema check, and domain assertions in a passing workflow.",
        "",
        "| Tool | Grant options and prerequisites | Discovery and input | Execution and output | Negative authorization | REST parity | Median seconds | Maximum bytes |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for tool in inventory["tools"]:
        name = tool["name"]
        grants = [
            " + ".join((entry["name"], *entry["required_permissions"]))
            for entry in tool["permissions"]
            if entry["available"]
        ]
        permissions = (
            " · ".join(grants)
            if "external_agent" in tool["supported_callers"]
            else "Human session"
        )
        comparison = "PASS" if name in parity else "See workflow scope"
        if name in blocked:
            lines.append(
                f"| {name} | {permissions} | PASS | Blocked by unavailable embedding runtime | PASS | {comparison} | — | — |"
            )
        else:
            timings, sizes = zip(*successful[name], strict=True)
            lines.append(
                f"| {name} | {permissions} | PASS | PASS | PASS | {comparison} | {statistics.median(timings):.3f} | {max(sizes)} |"
            )
    output.mkdir(parents=True, exist_ok=True)
    (output / "tool-matrix.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (output / "runtime-inventory.json").write_text(
        json.dumps(inventory, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"Verified authorization for {len(names)} tools and successful execution for {len(successful)}."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--allow-missing-embedding",
        action="store_true",
        help="Record the verified Issue similarity dependency outage as blocked.",
    )
    parser.add_argument("junit", type=Path, nargs="+")
    options = parser.parse_args()
    reconcile(
        options.junit,
        options.output,
        allow_missing_embedding=options.allow_missing_embedding,
    )
