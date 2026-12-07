import argparse
import importlib
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import seed_demo


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch) -> Mock:
    # Exercise orchestration without connecting to or writing any database.
    monkeypatch.setattr(sys, "argv", ["seed_demo", "--confirm"])
    monkeypatch.setattr(seed_demo, "application_environment", lambda: "DEVELOPMENT")
    monkeypatch.setattr(
        seed_demo,
        "DATABASE_URL",
        seed_demo.DATABASE_URL.set(database="demo_configured"),
    )
    run = Mock()
    monkeypatch.setattr(seed_demo.subprocess, "run", run)
    return run


def expected_steps(database: str) -> list[tuple[str, list[str]]]:
    # Lock down the catalogue dependency order and each existing CLI's acknowledgement contract.
    development = ["--development-database", database, "--confirm"]
    acknowledged = ["--database-name", database, "--confirm"]
    source = ["--source-system-code", "marketplace"]
    return [
        ("seed_reference_data", [*development, *source, "--defer-data-use-contracts"]),
        ("seed_unity_catalog_demo", [*acknowledged, "--data-domain", "Customer"]),
        ("seed_unity_catalog_demo_lineage", acknowledged),
        ("seed_application_domains_and_daps", acknowledged),
        ("seed_dap_technical_assets", acknowledged),
        ("seed_domain_data_products", acknowledged),
        ("seed_domain_data_product_terms", acknowledged),
        ("seed_domain_data_quality", acknowledged),
        ("seed_domain_data_quality_history", acknowledged),
        ("seed_data_quality", [*development, *source]),
        ("seed_comments", development),
        (
            "seed_classifications",
            [*development, "--administrator-username", "john.doe"],
        ),
        ("seed_data_issues", ["--database-name", database, "--dry-run"]),
        ("seed_data_issues", acknowledged),
        ("seed_data_use_contract_odcs", development),
        ("seed_audit_explorer", acknowledged),
        ("seed_business_layer", acknowledged),
        ("seed_logical_data_models", acknowledged),
        ("seed_business_rules", acknowledged),
        ("seed_amlr", acknowledged),
        ("seed_demo_user_activity", acknowledged),
        ("seed_vertical_linkage", acknowledged),
    ]


@pytest.mark.parametrize("database", ["demo_configured", "another_demo"])
def test_complete_seed_uses_configured_database(
    monkeypatch: pytest.MonkeyPatch, runner: Mock, database: str
) -> None:
    # Every child uses the active configuration, with inherited terminal output for the initial password.
    monkeypatch.setattr(
        seed_demo, "DATABASE_URL", seed_demo.DATABASE_URL.set(database=database)
    )
    seed_demo.main()
    assert runner.call_count == 22
    for call, (module, arguments) in zip(
        runner.call_args_list, expected_steps(database), strict=True
    ):
        assert call.args == (
            [sys.executable, "-u", "-m", f"scripts.{module}", *arguments],
        )
        assert call.kwargs == {
            "cwd": Path(seed_demo.__file__).resolve().parents[1],
            "check": True,
        }


def test_seed_requires_confirmation(
    monkeypatch: pytest.MonkeyPatch, runner: Mock
) -> None:
    # Selecting a configured database never authorizes demo writes by itself.
    monkeypatch.setattr(sys, "argv", ["seed_demo"])
    with pytest.raises(SystemExit, match="Re-run with --confirm"):
        seed_demo.main()
    runner.assert_not_called()


def test_seed_refuses_production(monkeypatch: pytest.MonkeyPatch, runner: Mock) -> None:
    # A confirmation flag cannot bypass the production data protection.
    monkeypatch.setattr(seed_demo, "application_environment", lambda: "PRODUCTION")
    with pytest.raises(SystemExit, match="cannot run in production"):
        seed_demo.main()
    runner.assert_not_called()


@pytest.mark.parametrize("database", ["", " "])
def test_seed_requires_database(
    monkeypatch: pytest.MonkeyPatch, runner: Mock, database: str
) -> None:
    # Never acknowledge or seed an absent target.
    monkeypatch.setattr(
        seed_demo, "DATABASE_URL", seed_demo.DATABASE_URL.set(database=database)
    )
    with pytest.raises(SystemExit, match="nonblank DB_NAME"):
        seed_demo.main()
    runner.assert_not_called()


@pytest.mark.parametrize("failed_step", range(22))
def test_failed_seed_stops_later_phases(
    runner: Mock, failed_step: int, capsys: pytest.CaptureFixture[str]
) -> None:
    # A failed prerequisite must not trigger downstream writes or a success message.
    runner.side_effect = [None] * failed_step + [
        subprocess.CalledProcessError(2, ["seed"])
    ]
    module = expected_steps("demo_configured")[failed_step][0]
    with pytest.raises(SystemExit, match=rf"scripts\.{module} exited with status 2"):
        seed_demo.main()
    assert runner.call_count == failed_step + 1
    output = capsys.readouterr().out
    assert f"FAILED [{failed_step + 1}/22]" in output
    assert f"DONE [{failed_step + 1}/22]" not in output
    assert "Complete demo seed finished successfully." not in output


def test_user_activity_is_included_by_default(runner: Mock) -> None:
    # Disabling fictional accounts happens only after the full catalogue is populated.
    seed_demo.main()
    assert runner.call_count == 22
    assert runner.call_args_list[-2].args[0] == [
        sys.executable,
        "-u",
        "-m",
        "scripts.seed_demo_user_activity",
        "--database-name",
        "demo_configured",
        "--confirm",
    ]


def test_existing_source_code_is_forwarded(
    monkeypatch: pytest.MonkeyPatch, runner: Mock
) -> None:
    # Reuse an existing registration of the configured database across discovery and quality phases.
    monkeypatch.setattr(
        sys, "argv", ["seed_demo", "--confirm", "--source-system-code", "existing"]
    )
    seed_demo.main()
    for index in (0, 9):
        command = runner.call_args_list[index].args[0]
        assert command[command.index("--source-system-code") + 1] == "existing"


def test_every_seed_script_is_accounted_for(runner: Mock) -> None:
    # New seed files must be wired into the runner or explicitly classified by execution scope.
    seed_demo.main()
    executed = {
        call.args[0][3].removeprefix("scripts.") for call in runner.call_args_list
    }
    nested = {
        "seed_bootstrap",  # Reference bootstrap and its scan worker.
        "seed_data_products",  # Reference phase also seeds business Tags and Comments.
        "seed_critical_data_elements",  # Reference phase also seeds CDE Tags.
        "seed_unity_domain_policy",  # Administrator policy is ready before reference Products.
        "seed_unity_domain_groups",  # Technical inventory publishes retained exclusions.
        "seed_tags",  # CDE, Product and Unity phases cover the supported target families.
    }
    schema_and_runner = {
        "seed_default_metamodel",  # Installed by migrations before demo writes.
        "seed_demo",
    }
    standalone_overlays: set[str] = {
        "seed_marketplace_linkage",  # Curates and assigns the scanned local database to IT.
    }
    inventory = {
        path.stem for path in Path(seed_demo.__file__).parent.glob("seed_*.py")
    }
    assert inventory == executed | nested | schema_and_runner | standalone_overlays
    assert not executed & nested
    assert not executed & standalone_overlays


@pytest.mark.parametrize("partial", [False, True])
def test_vertical_linkage_is_one_explicit_final_overlay(
    monkeypatch: pytest.MonkeyPatch, runner: Mock, partial: bool
) -> None:
    # Previous flags never duplicate the Business layer or its final linkage phase.
    arguments = [
        "seed_demo",
        "--confirm",
        "--with-user-activity",
        "--with-vertical-linkage",
    ]
    if partial:
        arguments.append("--allow-partial-vertical-linkage")
    monkeypatch.setattr(sys, "argv", arguments)
    seed_demo.main()
    modules = [call.args[0][3] for call in runner.call_args_list]
    assert modules[-3:] == [
        "scripts.seed_amlr",
        "scripts.seed_demo_user_activity",
        "scripts.seed_vertical_linkage",
    ]
    assert modules.count("scripts.seed_vertical_linkage") == 1
    assert modules.count("scripts.seed_business_layer") == 1
    assert modules.count("scripts.seed_demo_user_activity") == 1
    assert "--allow-partial" not in runner.call_args.args[0]


def test_previous_partial_flag_is_compatible_with_complete_default(
    monkeypatch: pytest.MonkeyPatch, runner: Mock
) -> None:
    # Previous callers still load all phases, including every available curated mapping.
    monkeypatch.setattr(
        sys, "argv", ["seed_demo", "--confirm", "--allow-partial-vertical-linkage"]
    )
    seed_demo.main()
    assert runner.call_count == 22
    assert "--allow-partial" not in runner.call_args.args[0]


@pytest.mark.parametrize(
    ("prerequisite", "dependent"),
    [
        ("seed_reference_data", "seed_unity_catalog_demo"),
        ("seed_reference_data", "seed_application_domains_and_daps"),
        ("seed_unity_catalog_demo", "seed_unity_catalog_demo_lineage"),
        ("seed_application_domains_and_daps", "seed_dap_technical_assets"),
        ("seed_dap_technical_assets", "seed_domain_data_products"),
        ("seed_domain_data_products", "seed_domain_data_product_terms"),
        ("seed_domain_data_product_terms", "seed_domain_data_quality"),
        ("seed_domain_data_quality", "seed_domain_data_quality_history"),
        ("seed_unity_catalog_demo", "seed_data_quality"),
        ("seed_reference_data", "seed_data_quality"),
        ("seed_unity_catalog_demo", "seed_comments"),
        ("seed_reference_data", "seed_comments"),
        ("seed_unity_catalog_demo", "seed_classifications"),
        ("seed_domain_data_quality_history", "seed_data_issues"),
        ("seed_classifications", "seed_data_use_contract_odcs"),
        ("seed_data_issues", "seed_data_use_contract_odcs"),
        ("seed_data_quality", "seed_data_use_contract_odcs"),
        ("seed_data_use_contract_odcs", "seed_audit_explorer"),
        ("seed_audit_explorer", "seed_logical_data_models"),
        ("seed_logical_data_models", "seed_demo_user_activity"),
        ("seed_reference_data", "seed_business_rules"),
        ("seed_logical_data_models", "seed_business_rules"),
        ("seed_domain_data_quality", "seed_business_rules"),
        ("seed_data_quality", "seed_business_rules"),
        ("seed_business_rules", "seed_demo_user_activity"),
        ("seed_audit_explorer", "seed_demo_user_activity"),
        ("seed_reference_data", "seed_business_layer"),
        ("seed_business_layer", "seed_logical_data_models"),
        ("seed_business_layer", "seed_vertical_linkage"),
        ("seed_logical_data_models", "seed_vertical_linkage"),
    ],
)
def test_seed_prerequisites_precede_dependents(
    monkeypatch: pytest.MonkeyPatch,
    runner: Mock,
    prerequisite: str,
    dependent: str,
) -> None:
    # Assert dependency edges independently of the exact full sequence snapshot.
    monkeypatch.setattr(sys, "argv", ["seed_demo", "--confirm", "--with-user-activity"])
    seed_demo.main()
    modules = [
        call.args[0][3].removeprefix("scripts.") for call in runner.call_args_list
    ]
    assert modules.index(prerequisite) < modules.index(dependent)


def test_issue_dry_run_precedes_writes_and_contracts(runner: Mock) -> None:
    # Both preflight and persistence are deliberate issue phases, not duplicate seed execution.
    seed_demo.main()
    commands = [call.args[0] for call in runner.call_args_list]
    issues = [
        command for command in commands if command[3] == "scripts.seed_data_issues"
    ]
    assert len(issues) == 2
    assert issues[0][-1] == "--dry-run"
    assert issues[1][-1] == "--confirm"
    assert commands.index(issues[0]) < commands.index(issues[1]) < len(commands) - 1
    assert commands[-8][3] == "scripts.seed_data_use_contract_odcs"
    assert commands[-7][3] == "scripts.seed_audit_explorer"
    assert commands[-6][3] == "scripts.seed_business_layer"
    assert commands[-5][3] == "scripts.seed_logical_data_models"
    assert commands[-4][3] == "scripts.seed_business_rules"
    assert commands[-3][3] == "scripts.seed_amlr"
    assert commands[-2][3] == "scripts.seed_demo_user_activity"
    assert commands[-1][3] == "scripts.seed_vertical_linkage"


def test_all_child_commands_match_real_cli_parsers(
    monkeypatch: pytest.MonkeyPatch, runner: Mock
) -> None:
    # Validate actual CLI flags without executing any child database work.
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "seed_demo",
            "--confirm",
            "--with-user-activity",
            "--with-vertical-linkage",
            "--allow-partial-vertical-linkage",
        ],
    )
    seed_demo.main()
    parse_args = argparse.ArgumentParser.parse_args

    class Parsed(Exception):
        pass

    def stop_after_parsing(parser, *args, **kwargs):
        parse_args(parser, *args, **kwargs)
        raise Parsed

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", stop_after_parsing)
    for call in runner.call_args_list:
        command = call.args[0]
        module = importlib.import_module(command[3])
        monkeypatch.setattr(sys, "argv", [command[3], *command[4:]])
        with pytest.raises(Parsed):
            module.main()


@pytest.mark.parametrize("with_user_activity", [False, True])
def test_progress_names_every_stage_and_subject(
    monkeypatch: pytest.MonkeyPatch,
    runner: Mock,
    capsys: pytest.CaptureFixture[str],
    with_user_activity: bool,
) -> None:
    # The old activity flag and the default command both report every standard demo phase.
    if with_user_activity:
        monkeypatch.setattr(
            sys, "argv", ["seed_demo", "--confirm", "--with-user-activity"]
        )
    seed_demo.main()
    assert runner.call_count == 22
    output = capsys.readouterr().out
    previous_end = -1
    for index, call in enumerate(runner.call_args_list, start=1):
        command = call.args[0]
        module = command[3].removeprefix("scripts.")
        subject = seed_demo.SUBJECTS[module]
        if "--dry-run" in command:
            subject += " (dry-run)"
        label = f"[{index}/{runner.call_count}] {subject}"
        start = output.index(f"START {label}")
        running = output.index(f"Running scripts.{module}", start)
        end = output.index(f"DONE {label}", running)
        assert previous_end < start < running < end
        previous_end = end
    assert output.index("Complete demo seed finished successfully.") > previous_end
