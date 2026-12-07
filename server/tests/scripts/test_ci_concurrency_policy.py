"""Protected changes require an explicit, verified execution rather than a skipped job."""

import re
import subprocess
from pathlib import Path

import pytest
import yaml

from scripts import ci_concurrency_policy as policy


@pytest.mark.parametrize(
    "path",
    sorted(policy.ALWAYS)
    + ["server/app/core/database/session.py", "server/migrations/new.py"],
)
def test_gate_and_shared_transaction_changes_require_execution(path):
    assert policy.requires_concurrency({path}, ({}, {}))


@pytest.mark.parametrize(
    "path",
    ["client/src/App.vue", "docs/development.md", "server/app/unrelated/router.py"],
)
def test_unrelated_changes_remain_lightweight(path):
    sources = {
        "server/app/data_quality/service.py": "",
        "server/app/unrelated/router.py": "",
    }
    assert not policy.requires_concurrency({path}, (sources,))


@pytest.mark.parametrize(
    "changed",
    ["server/app/shared/transactions.py", "server/app/data_quality/service.py"],
)
def test_transitive_and_deleted_dependencies_use_both_revisions(changed):
    base = {
        "server/app/data_quality/service.py": "from app.collaborator import helper",
        "server/app/collaborator.py": "from app.shared.transactions import lock",
        "server/app/shared/transactions.py": "",
    }
    head = {"server/app/data_quality/service.py": ""}
    assert policy.requires_concurrency({changed}, (base, head))


def test_new_entrypoint_and_package_initialization_are_protected():
    sources = {
        "server/app/data_products/publication_service.py": "import app.shared.operations",
        "server/app/shared/operations.py": "",
        "server/app/shared/__init__.py": "import app.transaction_hooks",
        "server/app/transaction_hooks.py": "",
        "server/app/other_entrypoint.py": "from app.data_products.publication_service import publish",
    }
    for path in ("server/app/other_entrypoint.py", "server/app/transaction_hooks.py"):
        assert policy.requires_concurrency({path}, (sources,))


@pytest.mark.parametrize(
    "source",
    [
        "importlib.import_module(configured_name)",
        "from importlib import import_module as load\nload(configured_name)",
    ],
)
def test_opaque_import_in_protected_workflow_is_conservative(source):
    sources = {
        "server/app/data_quality/service.py": source,
        "server/app/plugin.py": "",
    }
    assert policy.requires_concurrency({"server/app/plugin.py"}, (sources,))


def test_model_consumers_and_global_fixture_composition_do_not_gate_unrelated_routes():
    sources = {
        "server/app/data_products/model.py": "",
        "server/app/data_products/publication_service.py": "",
        "server/app/main.py": "import app.unrelated.router",
        "server/tests/conftest.py": "from app import main",
        "server/tests/data_products/test_release_publication_concurrency_mysql.py": "from tests import conftest",
        "server/app/unrelated/router.py": "from app.data_products.model import DataProduct",
    }
    assert not policy.requires_concurrency(
        {"server/app/unrelated/router.py"}, (sources,)
    )
    assert policy.requires_concurrency({"server/tests/conftest.py"}, (sources,))


def test_entrypoint_helpers_are_transitively_protected():
    sources = {
        "server/app/data_products/publication_service.py": "",
        "server/app/other_entrypoint.py": "from app.data_products.publication_service import publish\nfrom app.request_projection import project",
        "server/app/request_projection.py": "",
    }
    assert policy.requires_concurrency({"server/app/request_projection.py"}, (sources,))


def test_publication_cli_and_its_shared_helpers_require_execution():
    sources = {
        "server/app/data_products/publication_service.py": "",
        "server/scripts/publication.py": "from app.data_products.publication_service import publish\nfrom scripts.fixture_projection import project",
        "server/scripts/fixture_projection.py": "",
    }
    assert policy.requires_concurrency(
        {"server/scripts/fixture_projection.py"}, (sources,)
    )


@pytest.mark.parametrize(
    "module,expected", [("external_driver", False), ("app.plugin", True)]
)
def test_private_literal_loader_helpers_distinguish_external_packages_from_application_modules(
    module, expected
):
    sources = {
        "server/app/data_quality/service.py": f"from importlib import import_module as load\n"
        f'def _probe(name):\n    load(name)\n_probe("{module}")\n',
        "server/app/plugin.py": "",
    }
    assert policy.requires_concurrency({"server/app/plugin.py"}, (sources,)) is expected


def test_rebound_loader_parameter_remains_opaque():
    sources = {
        "server/app/data_quality/service.py": 'from importlib import import_module\ndef _probe(name):\n    name = configured\n    import_module(name)\n_probe("external_driver")',
        "server/app/plugin.py": "",
    }
    assert policy.requires_concurrency({"server/app/plugin.py"}, (sources,))


def test_exported_loader_helper_does_not_infer_only_its_local_calls():
    sources = {
        "server/app/data_quality/service.py": 'from importlib import import_module\ndef _probe(name):\n    import_module(name)\n_probe("external_driver")',
        "server/app/entrypoint.py": "from app.data_quality.service import _probe\n_probe(configured_name)",
        "server/app/plugin.py": "",
    }
    assert policy.requires_concurrency({"server/app/plugin.py"}, (sources,))


@pytest.mark.parametrize(
    "selection,required,execution,verified",
    [
        ("failure", "true", "success", "true"),
        ("success", "", "skipped", ""),
        ("success", "true", "skipped", ""),
        ("success", "true", "failure", "true"),
        ("success", "true", "cancelled", ""),
        ("success", "true", "success", ""),
        ("success", "true", "success", "false"),
    ],
)
def test_failed_skipped_or_absent_required_execution_cannot_pass(
    selection, required, execution, verified
):
    with pytest.raises(ValueError):
        policy.verify_receipt(selection, required, execution, verified)


def test_required_pass_is_distinct_from_not_required():
    assert (
        policy.verify_receipt("success", "true", "success", "true") == "REQUIRED_PASS"
    )
    assert policy.verify_receipt("success", "false", "skipped", "") == "NOT_REQUIRED"


def test_manual_workflow_requires_and_verifies_reusable_execution():
    # Release concurrency runs on dispatch even though routine application CI is automatic.
    root = Path(__file__).resolve().parents[3]
    workflow = yaml.load(
        (root / ".github/workflows/ci.yml").read_text(), Loader=yaml.BaseLoader
    )
    assert "workflow_dispatch" in workflow["on"]
    jobs = workflow["jobs"]
    selection = jobs["concurrency-selection"]
    assert selection["if"] == "github.event_name == 'workflow_dispatch'"
    assert selection["steps"] == [
        {
            "name": "Require concurrency checks for manual validation",
            "id": "select",
            "run": 'echo "required=true" >> "$GITHUB_OUTPUT"',
        }
    ]
    execution = jobs["required-concurrency"]
    assert execution["uses"] == "./.github/workflows/postgresql-concurrency.yml"
    assert execution["needs"] == "concurrency-selection"
    assert (
        execution["if"]
        == "${{ needs.concurrency-selection.outputs.required == 'true' }}"
    )
    receipt = jobs["concurrency-receipt"]
    assert (
        receipt["if"] == "${{ always() && github.event_name == 'workflow_dispatch' }}"
    )
    assert set(receipt["needs"]) == {"concurrency-selection", "required-concurrency"}
    assert (
        receipt["steps"][-1]["env"]["CONCURRENCY_VERIFIED"]
        == "${{ needs.required-concurrency.outputs.verified }}"
    )


@pytest.mark.parametrize(
    ("backend", "concurrency", "expected"),
    [
        ("success", "success", 0),
        ("failure", "success", 1),
        ("success", "failure", 1),
        ("success", "skipped", 1),
        ("cancelled", "success", 1),
    ],
)
def test_backend_release_receipt_requires_both_green_jobs(
    backend, concurrency, expected
):
    # A missing or unsuccessful validation job must never produce a green release receipt.
    root = Path(__file__).resolve().parents[3]
    workflow = yaml.load(
        (root / ".github/workflows/ci.yml").read_text(), Loader=yaml.BaseLoader
    )
    receipt = workflow["jobs"]["backend-release-receipt"]
    assert (
        receipt["if"] == "${{ always() && github.event_name == 'workflow_dispatch' }}"
    )
    assert set(receipt["needs"]) == {"backend", "concurrency-receipt"}
    step = receipt["steps"][0]
    assert step["env"] == {
        "BACKEND_RESULT": "${{ needs.backend.result }}",
        "CONCURRENCY_RESULT": "${{ needs.concurrency-receipt.result }}",
    }
    result = subprocess.run(
        ["bash", "-c", step["run"]],
        env={"BACKEND_RESULT": backend, "CONCURRENCY_RESULT": concurrency},
        capture_output=True,
        check=False,
        timeout=5,
    )
    assert result.returncode == expected


@pytest.mark.parametrize("backend", ["success", "failure", "cancelled", "skipped"])
@pytest.mark.parametrize("client", ["success", "failure", "cancelled", "skipped"])
def test_required_application_check_reports_both_jobs(
    backend: str, client: str
) -> None:
    # Every PR needs a merge check, and only two successful jobs can satisfy it.
    root = Path(__file__).resolve().parents[3]
    workflow = yaml.load(
        (root / ".github/workflows/ci.yml").read_text(), Loader=yaml.BaseLoader
    )
    assert workflow["on"]["pull_request"] == {"branches": ["main"]}
    assert workflow["on"]["push"] == {"branches": ["main"]}
    receipt = workflow["jobs"]["application-checks"]
    assert receipt["name"] == "Required application checks"
    assert receipt["if"] == "always()"
    assert set(receipt["needs"]) == {"backend", "client"}
    step = receipt["steps"][0]
    assert step["env"] == {
        "BACKEND_RESULT": "${{ needs.backend.result }}",
        "CLIENT_RESULT": "${{ needs.client.result }}",
    }
    result = subprocess.run(
        ["bash", "-c", step["run"]],
        env={"BACKEND_RESULT": backend, "CLIENT_RESULT": client},
        capture_output=True,
        check=False,
        timeout=5,
    )
    assert (result.returncode == 0) == (backend == client == "success")


@pytest.mark.parametrize("filename", ["ci.yml", "postgresql-concurrency.yml"])
def test_release_validation_uses_immutable_dependencies(filename: str) -> None:
    # Moving upstream tags must never change the code that produces validation receipts.
    root = Path(__file__).resolve().parents[3]
    workflow = yaml.load(
        (root / ".github/workflows" / filename).read_text(), Loader=yaml.BaseLoader
    )
    for job in workflow["jobs"].values():
        for step in (job, *job.get("steps", [])):
            action = step.get("uses")
            if action and not action.startswith("./"):
                assert re.fullmatch(r".+@[0-9a-f]{40}", action), action

        for service in job.get("services", {}).values():
            image = service["image"]
            assert re.fullmatch(r".+@sha256:[0-9a-f]{64}", image), image
        if "container" in job:
            container = job["container"]
            image = container if isinstance(container, str) else container["image"]
            assert re.fullmatch(r".+@sha256:[0-9a-f]{64}", image), image
