"""Check the demo model contract and CLI database acknowledgement without database writes."""

from dataclasses import replace

import pytest
from sqlalchemy.orm import Session

from scripts import seed_business_layer as seed_script
from scripts.reference_business_layer import MODELS


def test_models_cover_real_reference_domains_with_connected_characteristics() -> None:
    """Keep exactly sixty Objects and one hundred eighty Attributes grounded in existing vocabulary."""
    seed_script.validate_definitions()
    assert sum(len(m.objects) for m in MODELS) == 6 * len(MODELS)
    assert sum(len(m.attributes) for m in MODELS) == 18 * len(MODELS)
    assert sum(
        len(m.object_links) + len(m.objects) + len(m.attributes) + 1 for m in MODELS
    ) == 30 * len(MODELS)
    assert {p for m in MODELS for _, p, _ in m.object_links} == {
        "part_of",
        "related_to",
        "is_a",
        "derived_from",
    }


def test_incomplete_model_is_rejected_before_database_access(monkeypatch) -> None:
    """A missing characteristic cannot silently reduce a domain's promised demo coverage."""
    broken = replace(MODELS[0], attributes=MODELS[0].attributes[:-1])
    monkeypatch.setattr(seed_script, "MODELS", (broken, *MODELS[1:]))
    with pytest.raises(RuntimeError, match="six-Object/eighteen-Attribute"):
        seed_script.validate_definitions()


@pytest.mark.parametrize("mode", ["--dry-run", "--confirm"])
def test_cli_rejects_mismatched_database_before_opening_session(
    monkeypatch, mode
) -> None:
    """The acknowledgement never redirects a command to an unintended catalogue."""
    monkeypatch.setattr(
        "sys.argv",
        ["seed_business_layer", "--database-name", "not-the-configured-database", mode],
    )
    with pytest.raises(SystemExit, match="must match DB_NAME"):
        seed_script.main()


def test_production_seed_is_rejected_before_any_session_use(monkeypatch) -> None:
    """Direct seed callers receive the same development-only protection as the CLI."""
    monkeypatch.setattr(seed_script, "application_environment", lambda: "PRODUCTION")
    with pytest.raises(RuntimeError, match="cannot run in production"):
        with Session() as db:
            seed_script.seed(db)
