"""The required race gate cannot pass on omitted, skipped or stale results."""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

from scripts import ci_concurrency as gate


@pytest.fixture
def ci_environment(monkeypatch):
    # Unit gate orchestration uses the same explicit safety prerequisites as disposable CI.
    for key, value in {
        "CI": "true",
        "ENV": "test",
        "PYTHON_DOTENV_DISABLED": "1",
        "DB_HOST": "127.0.0.1",
        "DB_NAME": gate.SUITES["publication"].database,
    }.items():
        monkeypatch.setenv(key, value)


def write_report(path, suite, *, outcome=None, names=None):
    # Fabricate only the reporting contract; real PostgreSQL interleavings are verified in their own gate.
    document = ET.Element("testsuites")
    tests = ET.SubElement(document, "testsuite")
    for index, name in enumerate(names if names is not None else suite.tests):
        case = ET.SubElement(
            tests, "testcase", classname=f"tests.{suite.module}", name=name
        )
        if outcome is not None and index == 0:
            ET.SubElement(case, outcome)
    ET.ElementTree(document).write(path)


@pytest.mark.parametrize(
    "outcome,field",
    [
        (None, "passed"),
        ("skipped", "skipped"),
        ("failure", "failed"),
        ("error", "errors"),
    ],
)
def test_report_counts_record_actual_outcomes(tmp_path, outcome, field):
    # A zero pytest exit cannot substitute for checking every expected case outcome.
    suite = gate.SUITES["publication"]
    report = tmp_path / "pytest.xml"
    write_report(report, suite, outcome=outcome)
    counts = gate.report_counts(suite, report)
    assert counts["collected"] == 4
    assert counts[field] == (4 if outcome is None else 1)


@pytest.mark.parametrize("names", [(), ("unrelated",), ("duplicate",) * 4])
def test_changed_missing_or_duplicate_cases_fail(tmp_path, names):
    # Collection filters and accidental substitutions must require a reviewed contract change.
    report = tmp_path / "pytest.xml"
    suite = gate.SUITES["publication"]
    write_report(report, suite, names=names)
    with pytest.raises(gate.GateFailure, match="identities/count"):
        gate.report_counts(suite, report)


@pytest.mark.parametrize("content", [None, "<broken>"])
def test_missing_or_truncated_report_fails(tmp_path, content):
    # Collection crashes and interrupted report writes cannot reuse a previous pass.
    report = tmp_path / "pytest.xml"
    if content is not None:
        report.write_text(content)
    with pytest.raises(gate.GateFailure, match="Missing or malformed"):
        gate.report_counts(gate.SUITES["publication"], report)


@pytest.mark.parametrize(
    "key,value",
    [
        ("CI", "false"),
        ("ENV", "production"),
        ("PYTHON_DOTENV_DISABLED", "0"),
        ("DB_HOST", "external.invalid"),
        ("DB_NAME", "marketplace"),
    ],
)
def test_wrong_environment_fails_before_database_access(
    ci_environment, monkeypatch, tmp_path, key, value
):
    # Even a deliberately misconfigured gate must not inspect, migrate or reset an application database.
    monkeypatch.setenv(key, value)
    monkeypatch.setattr(
        gate, "require_empty_schema", lambda: pytest.fail("Unexpected database access")
    )
    assert gate.run_gate("publication", tmp_path) == 1
    assert (
        json.loads((tmp_path / "publication/summary.json").read_text())["status"]
        == "FAIL"
    )


@pytest.mark.parametrize(
    "suite", [suite for suite in gate.SUITES.values() if suite.flag]
)
def test_missing_opt_in_fails_instead_of_skipping(ci_environment, monkeypatch, suite):
    # The expected suffix alone does not enable the owner/API/Data Quality interleavings.
    monkeypatch.setenv("DB_NAME", suite.database)
    monkeypatch.delenv(suite.flag, raising=False)
    with pytest.raises(gate.GateFailure, match="opt-in"):
        gate.require_disposable_environment(suite)


def test_stale_xml_is_never_accepted(ci_environment, monkeypatch, tmp_path):
    # A failed collection must remove the prior XML before trying the new pytest process.
    destination = tmp_path / "publication"
    destination.mkdir()
    write_report(destination / "pytest.xml", gate.SUITES["publication"])
    monkeypatch.setattr(gate, "require_empty_schema", lambda: None)
    responses = iter([0, 2])
    monkeypatch.setattr(gate, "run_command", lambda *_: next(responses))
    assert gate.run_gate("publication", tmp_path) == 1
    summary = json.loads((destination / "summary.json").read_text())
    assert summary["pytest_exit_code"] == 2 and summary["status"] == "FAIL"
    assert not (destination / "pytest.xml").exists()


def test_migration_failure_prevents_pytest_and_retains_summary(
    ci_environment, monkeypatch, tmp_path
):
    # Never exercise race fixtures against a partial migration or disguise the command failure.
    monkeypatch.setattr(gate, "require_empty_schema", lambda: None)
    calls = []

    def fail(arguments, *_):
        calls.append(arguments)
        return 1

    monkeypatch.setattr(gate, "run_command", fail)
    assert gate.run_gate("publication", tmp_path) == 1
    assert len(calls) == 1 and "alembic" in calls[0]
    summary = json.loads((tmp_path / "publication/summary.json").read_text())
    assert summary["migration_exit_code"] == 1 and "pytest_exit_code" not in summary


def test_hung_command_is_bounded_and_retains_log(tmp_path):
    # The runner's deadline must fire before an entire CI job loses the chance to upload its artifacts.
    log = tmp_path / "timeout.log"
    with pytest.raises(gate.GateFailure, match="gate budget"):
        gate.run_command(
            [sys.executable, "-c", "import time; time.sleep(5)"], log, 0.05
        )
    assert log.exists()


@pytest.mark.parametrize("kind", ["skip", "xfail", "xpass"])
def test_real_pytest_skip_or_xfail_cannot_turn_gate_green(
    ci_environment, monkeypatch, tmp_path, kind
):
    # Exercise actual pytest/JUnit semantics: a skipped or expected-failed run normally exits successfully.
    monkeypatch.chdir(tmp_path)
    tests = tmp_path / "tests"
    tests = tests / "domain"
    tests.mkdir(parents=True)
    marker = (
        "@pytest.mark.skip(reason='probe')"
        if kind == "skip"
        else "@pytest.mark.xfail(reason='probe')"
    )
    assertion = "False" if kind == "xfail" else "True"
    (tests / "test_probe.py").write_text(
        f"import pytest\n{marker}\ndef test_probe():\n    assert {assertion}\n"
    )
    suite = gate.Suite(
        gate.SUITES["publication"].database, "domain.test_probe", ("test_probe",)
    )
    monkeypatch.setitem(gate.SUITES, "probe", suite)
    monkeypatch.setattr(gate, "require_empty_schema", lambda: None)
    original = gate.run_command

    def run(arguments, log, timeout):
        # Only migration is isolated; pytest really runs the tiny fixture outside the application tree.
        return 0 if "alembic" in arguments else original(arguments, log, timeout)

    monkeypatch.setattr(gate, "run_command", run)
    reports = tmp_path / "reports"
    assert gate.run_gate("probe", reports) == 1
    summary = json.loads((reports / "probe/summary.json").read_text())
    assert summary["status"] == "FAIL"
    assert summary["pytest_exit_code"] == (1 if kind == "xpass" else 0)
    assert summary["actual"]["failed" if kind == "xpass" else "skipped"] == 1


def test_workflow_executes_all_contracts_sequentially_and_keeps_failures():
    # Workflow wiring must not drift from schema names, flags, expected counts or fail-closed runner behavior.
    workflow = yaml.load(
        (
            Path(__file__).resolve().parents[3]
            / ".github/workflows/postgresql-concurrency.yml"
        ).read_text(),
        Loader=yaml.BaseLoader,
    )
    assert set(workflow["on"]) == {"workflow_dispatch", "workflow_call"}
    job = workflow["jobs"]["backend-concurrency"]
    assert (
        "needs" not in job and "strategy" not in job and "continue-on-error" not in job
    )
    steps = job["steps"]
    prepare = next(step for step in steps if step.get("id") == "prepare")
    race_steps = [
        step
        for step in steps
        if "scripts.ci_concurrency --suite" in step.get("run", "")
    ]
    assert len(race_steps) == len(gate.SUITES)
    for (name, suite), step in zip(gate.SUITES.items(), race_steps, strict=True):
        assert step["run"].endswith("--suite " + name)
        assert step["if"] == "${{ !cancelled() && steps.prepare.outcome == 'success' }}"
        assert "continue-on-error" not in step
        settings = job["env"] | step.get("env", {})
        assert settings["DB_NAME"] == suite.database
        assert f'CREATE DATABASE "{suite.database}"' in prepare["run"]
        assert f"({len(suite.tests)} cases, zero skips)" in step["name"]
        if suite.flag:
            assert settings[suite.flag] == "1"
    artifact = next(
        step
        for step in steps
        if step.get("uses", "").startswith("actions/upload-artifact@")
    )
    assert artifact["if"] == "always()"
    assert artifact["with"]["path"] == "server/test-results/concurrency/"
    assert artifact["with"]["retention-days"] == "14"
    verify = next(step for step in steps if step.get("id") == "verify")
    assert "scripts.ci_concurrency --verify-all" in verify["run"]
    assert 'echo "verified=true"' in verify["run"]
    assert job["outputs"]["verified"] == "${{ steps.verify.outputs.verified }}"
    assert (
        workflow["on"]["workflow_call"]["outputs"]["verified"]["value"]
        == "${{ jobs.backend-concurrency.outputs.verified }}"
    )


@pytest.mark.parametrize(
    "problem",
    [None, "missing", "skip", "failed_migration", "missing_execution", "wrong_suite"],
)
def test_aggregate_requires_all_real_case_and_migration_receipts(tmp_path, problem):
    # A green job output requires complete evidence from every independent suite.
    for name, suite in gate.SUITES.items():
        destination = tmp_path / name
        destination.mkdir()
        write_report(destination / "pytest.xml", suite)
        summary = {
            "suite": name,
            "database": suite.database,
            "status": "PASS",
            "migration_exit_code": 0,
            "pytest_exit_code": 0,
            "actual": gate.report_counts(suite, destination / "pytest.xml"),
        }
        if name == "publication":
            if problem == "missing":
                continue
            if problem == "skip":
                write_report(destination / "pytest.xml", suite, outcome="skipped")
            if problem == "failed_migration":
                summary["migration_exit_code"] = 1
            if problem == "missing_execution":
                summary.pop("pytest_exit_code")
            if problem == "wrong_suite":
                summary["suite"] = "other"
        (destination / "summary.json").write_text(json.dumps(summary))
    assert gate.verify_reports(tmp_path) == (0 if problem is None else 1)
