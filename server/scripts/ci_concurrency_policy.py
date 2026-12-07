"""Select protected workflow changes from both revisions and verify their CI receipt."""

import argparse
import ast
import io
import os
import re
import subprocess
import tarfile
from collections.abc import Mapping
from importlib.util import resolve_name
from pathlib import Path

from scripts.ci_concurrency import SUITES

DOMAINS = ("data_products", "data_use_contracts", "data_quality")
WORKFLOWS = {
    "app.data_products.publication_service",
    "app.data_use_contracts.owner_workflow",
    "app.data_use_contracts.revision_service",
    "app.data_use_contracts.revision_runtime",
    "app.data_quality.service",
    "app.data_quality.scoring",
}
ALWAYS = {
    ".github/workflows/ci.yml",
    ".github/workflows/postgresql-concurrency.yml",
    "server/scripts/ci_concurrency.py",
    "server/scripts/ci_concurrency_policy.py",
    "server/tests/scripts/test_ci_concurrency.py",
    "server/tests/scripts/test_ci_concurrency_policy.py",
    "server/tests/conftest.py",
    "server/pyproject.toml",
    "server/uv.lock",
    "server/alembic.ini",
    "server/app/main.py",
}
PREFIXES = ("server/migrations/", "server/app/core/", "server/app/authorization/")


def protected_paths(sources: Mapping[str, str]) -> set[str]:
    # Follow imports rather than assuming a shared collaborator belongs to a protected folder.
    modules = {
        path.removeprefix("server/")
        .removesuffix(".py")
        .replace("/", ".")
        .removesuffix(".__init__"): path
        for path in sources
    }
    graph: dict[str, set[str]] = {}
    opaque: set[str] = set()
    for name, path in modules.items():
        package = name if path.endswith("/__init__.py") else name.rpartition(".")[0]
        imports: set[str] = set()
        tree = ast.parse(sources[path], filename=path)
        loaders = {"__import__", "import_module"} | {
            alias.asname or alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            and node.module in {"importlib", "builtins"}
            for alias in node.names
            if alias.name in {"import_module", "__import__"}
        }
        nodes = tuple(ast.walk(tree))
        inferred: dict[ast.Call, set[str]] = {}
        # Private availability probes can bind a loader parameter to literal external driver names.
        for function in tree.body:
            if not isinstance(
                function, ast.FunctionDef
            ) or not function.name.startswith("_"):
                continue
            parameters = function.args.posonlyargs + function.args.args
            if len(parameters) != 1 or function.decorator_list:
                continue
            parameter = parameters[0].arg
            body = tuple(ast.walk(function))
            parameter_loaders = [
                node
                for node in body
                if isinstance(node, ast.Call)
                and len(node.args) == 1
                and isinstance(node.args[0], ast.Name)
                and node.args[0].id == parameter
                and (
                    isinstance(node.func, ast.Name)
                    and node.func.id in loaders
                    or isinstance(node.func, ast.Attribute)
                    and node.func.attr == "import_module"
                )
            ]
            if not parameter_loaders:
                continue
            if any(
                other_path != path
                and other_path.startswith(("server/app/", "server/scripts/"))
                and re.search(rf"\b{re.escape(function.name)}\b", other_source)
                for other_path, other_source in sources.items()
            ) or any(
                isinstance(node, ast.Constant) and node.value == function.name
                for node in nodes
            ):
                continue
            calls = [
                node
                for node in nodes
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == function.name
            ]
            references = [
                node
                for node in nodes
                if isinstance(node, ast.Name) and node.id == function.name
            ]
            if (
                not calls
                or len(references) != len(calls)
                or any(
                    len(call.args) != 1
                    or call.keywords
                    or not isinstance(call.args[0], ast.Constant)
                    or not isinstance(call.args[0].value, str)
                    for call in calls
                )
            ):
                continue
            if any(
                isinstance(
                    node,
                    (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef),
                )
                and node is not function
                for node in body
            ):
                continue
            if any(
                isinstance(node, ast.Name)
                and node.id == parameter
                and isinstance(node.ctx, ast.Store)
                for node in body
            ):
                continue
            names = {
                argument.value
                for call in calls
                for argument in call.args
                if isinstance(argument, ast.Constant)
                and isinstance(argument.value, str)
            }
            for node in parameter_loaders:
                inferred[node] = names
        for node in nodes:
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                module = (
                    resolve_name("." * node.level + (node.module or ""), package)
                    if node.level
                    else node.module or ""
                )
                imports.add(module)
                imports.update(module + "." + alias.name for alias in node.names)
            elif isinstance(node, ast.Call) and (
                isinstance(node.func, ast.Name)
                and node.func.id in loaders
                or isinstance(node.func, ast.Attribute)
                and node.func.attr == "import_module"
            ):
                if node in inferred:
                    imports.update(inferred[node])
                elif (
                    node.args
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                ):
                    imports.add(node.args[0].value)
                else:
                    opaque.add(name)
        # Importing a child executes its package initializers as well.
        imports.update(
            ".".join(name.split(".")[:index])
            for index in range(1, len(name.split(".")))
        )
        graph[name] = imports & modules.keys()
    roots = {
        name
        for name in modules
        if any(
            name == f"app.{domain}" or name.startswith(f"app.{domain}.")
            for domain in DOMAINS
        )
    }
    roots.update(
        f"tests.{suite.module}"
        for suite in SUITES.values()
        if f"tests.{suite.module}" in modules
    )
    # Entrypoints and other callers can change the same workflow without editing its owner.
    # Protect callers of business operations, not every unrelated consumer of a shared model or DTO.
    callers = WORKFLOWS & modules.keys()
    while True:
        additions = {
            name
            for name, imports in graph.items()
            if imports & callers
            and name.startswith(("app.", "scripts."))
            and modules[name] not in ALWAYS
            and not modules[name].startswith(PREFIXES)
        } - callers
        if not additions:
            break
        callers.update(additions)
    dependencies = roots | callers
    pending = list(dependencies)
    while pending:
        current = pending.pop()
        # Global application/fixture composition is guarded directly, not expanded into every unrelated router.
        if modules[current] in {"server/app/main.py", "server/tests/conftest.py"}:
            continue
        for dependency in graph[current] - dependencies:
            dependencies.add(dependency)
            pending.append(dependency)
    if opaque & dependencies:
        return set(sources)
    return {modules[name] for name in dependencies | callers}


def requires_concurrency(
    changed: set[str], snapshots: tuple[Mapping[str, str], ...]
) -> bool:
    # Include deleted dependencies from the base revision, not just imports remaining in the head.
    if any(path in ALWAYS or path.startswith(PREFIXES) for path in changed):
        return True
    if not any(
        path.startswith(("server/app/", "server/tests/", "server/scripts/"))
        and path.endswith(".py")
        for path in changed
    ):
        return False
    return any(changed & protected_paths(sources) for sources in snapshots)


def snapshot(revision: str) -> dict[str, str]:
    # Read Git objects without checking out, executing, or extracting PR-controlled files.
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision):
        raise ValueError("Policy requires exact base/head commit hashes")
    archive = subprocess.run(
        ["git", "archive", revision, "server/app", "server/tests", "server/scripts"],
        check=True,
        stdout=subprocess.PIPE,
        cwd=Path(__file__).resolve().parents[2],
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        result = {}
        for member in files:
            if member.isfile() and member.name.endswith(".py"):
                source = files.extractfile(member)
                if source is None:
                    raise ValueError("Cannot read policy source")
                result[member.name] = source.read().decode("utf-8")
        return result


def verify_receipt(selection: str, required: str, execution: str, verified: str) -> str:
    # A missing selector/output or skipped required job is never a successful required execution.
    if selection != "success" or required not in {"true", "false"}:
        raise ValueError(
            "Concurrency selection failed or produced no explicit decision"
        )
    if required == "true":
        if execution != "success" or verified != "true":
            raise ValueError(
                "Required concurrency execution failed, was skipped, or lacks verified reports"
            )
        return "REQUIRED_PASS"
    if execution != "skipped":
        raise ValueError("Unexpected concurrency outcome for a non-required change")
    return "NOT_REQUIRED"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    select = commands.add_parser("select")
    select.add_argument("--base", required=True)
    select.add_argument("--head", required=True)
    commands.add_parser("receipt")
    arguments = parser.parse_args()
    try:
        if arguments.command == "select":
            snapshots = (snapshot(arguments.base), snapshot(arguments.head))
            changed = set(
                subprocess.run(
                    [
                        "git",
                        "diff",
                        "--no-renames",
                        "--name-only",
                        "-z",
                        arguments.base,
                        arguments.head,
                    ],
                    check=True,
                    stdout=subprocess.PIPE,
                    text=True,
                    cwd=Path(__file__).resolve().parents[2],
                )
                .stdout.rstrip("\0")
                .split("\0")
            )
            required = str(requires_concurrency(changed, snapshots)).lower()
            print(f"required={required}")
            with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
                output.write(f"required={required}\n")
        else:
            print(
                verify_receipt(
                    os.environ.get("SELECTION_RESULT", ""),
                    os.environ.get("CONCURRENCY_REQUIRED", ""),
                    os.environ.get("CONCURRENCY_RESULT", ""),
                    os.environ.get("CONCURRENCY_VERIFIED", ""),
                )
            )
        return 0
    except (ValueError, SyntaxError, OSError, subprocess.CalledProcessError) as error:
        print(f"Concurrency policy failed: {type(error).__name__}: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
