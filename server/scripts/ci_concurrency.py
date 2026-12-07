"""Run one isolated PostgreSQL concurrency gate and reject silently omitted scenarios."""

import argparse
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Suite:
    """Keep each gate's disposable schema, opt-in and exact behavioral cases together."""

    database: str
    module: str
    tests: tuple[str, ...]
    flag: str | None = None


SUITES = {
    "publication": Suite(
        "marketplace_ci_publication_concurrency_test",
        "data_products.test_release_publication_concurrency_mysql",
        (
            "test_concurrent_initial_publication_returns_one_immutable_receipt",
            "test_different_families_publication_race_has_exactly_one_winner",
            "test_same_family_patch_and_new_major_race_preserves_both_memberships",
            "test_predecessor_guard_uses_current_read_after_old_authentication_snapshot",
        ),
    ),
    "duc-owner": Suite(
        "marketplace_ci_duc_owner_concurrency_test",
        "data_use_contracts.test_duc_owner_concurrency_mysql",
        tuple(
            f"test_concurrent_owner_mutations[{mode}]"
            for mode in ("addendums", "approvals", "identical_retry")
        ),
        "RUN_DUC_OWNER_CONCURRENCY_TEST",
    ),
    "duc-revision": Suite(
        "marketplace_ci_duc_api_concurrency_test",
        "data_use_contracts.test_duc_revision_concurrency_mysql",
        tuple(
            f"test_draft_race_detects_stale_state_and_deduplicates_identical_requests[{same}]"
            for same in (False, True)
        ),
        "RUN_DUC_API_CONCURRENCY_TEST",
    ),
    "data-quality": Suite(
        "marketplace_ci_quality_concurrency_test",
        "data_quality.test_data_quality_concurrency_mysql",
        (
            *(
                f"test_stale_snapshot_cannot_replace_fresh_assessment[{change}]"
                for change in ("new_check", "weight", "execution_status")
            ),
            "test_simultaneous_different_checks_on_one_asset",
            "test_overlapping_multi_asset_ingestion_uses_one_lock_order",
        ),
        "RUN_DATA_QUALITY_CONCURRENCY_TEST",
    ),
}


class GateFailure(RuntimeError):
    """Expose a concise gate failure without recording connection credentials."""


def require_disposable_environment(suite: Suite) -> None:
    # A flag/schema typo must fail before migration DDL, never turn into a green skipped suite.
    if (
        os.environ.get("CI") != "true"
        or os.environ.get("ENV", "").lower() != "test"
        or os.environ.get("PYTHON_DOTENV_DISABLED") != "1"
        or os.environ.get("DB_HOST") not in {"127.0.0.1", "localhost"}
        or os.environ.get("DB_NAME") != suite.database
    ):
        raise GateFailure(
            "Select this gate's exact disposable loopback CI schema, ENV=test and PYTHON_DOTENV_DISABLED=1"
        )
    if suite.flag and os.environ.get(suite.flag) != "1":
        raise GateFailure(f"Required concurrency opt-in is missing: {suite.flag}=1")


def require_empty_schema() -> None:
    # Never reset a reused schema or discard immutable race evidence to make another attempt pass.
    from sqlalchemy import inspect
    from sqlalchemy.exc import SQLAlchemyError

    from app.core.database.session import engine

    try:
        with engine.connect() as connection:
            inspector = inspect(connection)
            if (
                engine.dialect.name != "postgresql"
                or inspector.get_table_names()
                or inspector.get_view_names()
            ):
                raise GateFailure(
                    "The gate requires a newly created empty PostgreSQL schema; retained evidence must remain intact"
                )
    except SQLAlchemyError:
        raise GateFailure(
            "Cannot inspect the disposable PostgreSQL schema; see service readiness and test credentials"
        ) from None
    finally:
        engine.dispose()


def report_counts(suite: Suite, path: Path) -> dict[str, int]:
    # Inspect actual testcase elements instead of trusting a successful pytest exit or XML summary attributes.
    try:
        cases = list(ET.parse(path).iter("testcase"))
    except (OSError, ET.ParseError):
        raise GateFailure("Missing or malformed fresh pytest JUnit report") from None
    counts = {
        "collected": len(cases),
        "passed": 0,
        "failed": 0,
        "errors": 0,
        "skipped": 0,
    }
    identities = []
    for case in cases:
        identities.append((case.get("classname"), case.get("name")))
        outcome = (
            "errors"
            if case.find("error") is not None
            else "failed"
            if case.find("failure") is not None
            else "skipped"
            if case.find("skipped") is not None
            else "passed"
        )
        counts[outcome] += 1
    expected = {(f"tests.{suite.module}", name) for name in suite.tests}
    if len(identities) != len(set(identities)) or set(identities) != expected:
        raise GateFailure(
            "Concurrency testcase identities/count changed; review the suite contract explicitly"
        )
    return counts


def run_command(arguments: list[str], log: Path, timeout: float) -> int:
    # Bound hung gate commands below the job deadline and retain their output on both success and failure.
    with log.open("w") as output:
        try:
            return subprocess.run(
                arguments,
                stdout=output,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                check=False,
            ).returncode
        except subprocess.TimeoutExpired:
            raise GateFailure(
                f"Concurrency command exceeded its {timeout}s gate budget; inspect {log.name}"
            ) from None


def run_gate(name: str, reports: Path) -> int:
    # A fresh report per invocation prevents stale passing XML from hiding a failed collection or migration.
    suite = SUITES[name]
    destination = reports / name
    destination.mkdir(parents=True, exist_ok=True)
    junit = destination / "pytest.xml"
    junit.unlink(missing_ok=True)
    summary: dict[str, object] = {
        "suite": name,
        "database": suite.database,
        "expected": {
            "collected": len(suite.tests),
            "passed": len(suite.tests),
            "failed": 0,
            "errors": 0,
            "skipped": 0,
        },
        "status": "FAIL",
    }
    try:
        require_disposable_environment(suite)
        require_empty_schema()
        migration = run_command(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            destination / "migration.log",
            180,
        )
        summary["migration_exit_code"] = migration
        if migration:
            raise GateFailure("Disposable-schema migration failed; pytest was not run")
        tests = run_command(
            [
                sys.executable,
                "-m",
                "pytest",
                "-ra",
                "-o",
                "xfail_strict=true",
                f"tests/{suite.module.replace('.', '/')}.py",
                f"--junitxml={junit}",
            ],
            destination / "pytest.log",
            120,
        )
        summary["pytest_exit_code"] = tests
        counts = report_counts(suite, junit)
        summary["actual"] = counts
        if tests or counts != summary["expected"]:
            raise GateFailure(
                "Concurrency gate requires every expected case to pass with zero skips, failures or errors"
            )
        summary["status"] = "PASS"
        return 0
    except (GateFailure, OSError) as error:
        summary["reason"] = (
            str(error)
            if isinstance(error, GateFailure)
            else "Unable to execute or retain concurrency gate output"
        )
        return 1
    finally:
        (destination / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(json.dumps(summary, sort_keys=True), flush=True)


def verify_reports(reports: Path) -> int:
    # A reusable workflow publishes success only after all fresh migration and testcase receipts agree.
    try:
        for name, suite in SUITES.items():
            destination = reports / name
            summary = json.loads((destination / "summary.json").read_text())
            counts = report_counts(suite, destination / "pytest.xml")
            if (
                not isinstance(summary, dict)
                or summary.get("suite") != name
                or summary.get("database") != suite.database
                or summary.get("status") != "PASS"
                or summary.get("migration_exit_code") != 0
                or summary.get("pytest_exit_code") != 0
                or summary.get("actual") != counts
                or counts["passed"] != len(suite.tests)
            ):
                raise GateFailure(
                    f"Required {name} migration/execution receipt is not a complete pass"
                )
        print(
            "All 14 required concurrency cases passed; zero skips, failures or errors"
        )
        return 0
    except (GateFailure, OSError, ValueError) as error:
        print(f"Concurrency verification failed: {error}")
        return 1


def main() -> int:
    # CI and local disposable reproductions use the same contract and checks.
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--suite", choices=tuple(SUITES))
    mode.add_argument("--verify-all", action="store_true")
    parser.add_argument(
        "--reports", type=Path, default=Path("test-results/concurrency")
    )
    arguments = parser.parse_args()
    return (
        verify_reports(arguments.reports)
        if arguments.verify_all
        else run_gate(arguments.suite, arguments.reports)
    )


if __name__ == "__main__":
    raise SystemExit(main())
