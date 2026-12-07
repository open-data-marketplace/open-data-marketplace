"""Check curated semantic context and the fail-closed seed CLI without a database."""

import sys
from unittest.mock import Mock

import pytest

from scripts import seed_vertical_linkage as script
from scripts.reference_vertical_linkage import VERTICAL_LINKS
from scripts.seed_reference_data import DOMAINS


def test_curated_definitions_reuse_existing_concepts() -> None:
    # Missing domain concepts must remain explicit gaps rather than manufactured metadata.
    script.validate_definitions()
    assert len(VERTICAL_LINKS) == 6 * len(DOMAINS)
    assert sum(len(p.attributes) for p in VERTICAL_LINKS) == 18 * len(DOMAINS)
    assert {p.domain_key for p in VERTICAL_LINKS} == {
        "customer",
        "finance",
        "life",
        "nonlife",
        "int",
        "hr",
        "it",
        "re",
        "risk",
        "bank",
    } | {d.key for d in DOMAINS if d.parent_key is not None}
    assert all(p.rationale for p in VERTICAL_LINKS if p.mapping_type != "EXACT")


@pytest.mark.parametrize(
    ("arguments", "environment", "message"),
    [
        ([], "DEVELOPMENT", "confirm or --dry-run"),
        (["--confirm"], "PRODUCTION", "cannot run in production"),
        (
            ["--confirm", "--database-name", "another"],
            "DEVELOPMENT",
            "must match DB_NAME",
        ),
    ],
)
def test_cli_refuses_unacknowledged_writes(
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    environment: str,
    message: str,
) -> None:
    # Database acknowledgement, write confirmation and production protection are independent.
    monkeypatch.setattr(script, "application_environment", lambda: environment)
    monkeypatch.setattr(script, "engine", Mock(url=Mock(database="vertical_test")))
    session = Mock()
    monkeypatch.setattr(script, "SessionLocal", session)
    monkeypatch.setattr(
        sys,
        "argv",
        ["seed_vertical_linkage", "--database-name", "vertical_test", *arguments],
    )
    with pytest.raises(SystemExit, match=message):
        script.main()
    session.assert_not_called()


def test_seed_refuses_production_even_without_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Programmatic callers cannot bypass the production protection with partial acceptance.
    monkeypatch.setattr(script, "application_environment", lambda: "PRODUCTION")
    db = Mock()
    with pytest.raises(RuntimeError, match="cannot run in production"):
        script.seed(db, allow_partial=True)
    db.begin.assert_not_called()
