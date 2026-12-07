"""Source-only checks for deterministic, non-destructive confidentiality decisions."""

from collections import Counter
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from scripts import seed_classifications as seed
from scripts.reference_classifications import decisions, validate_definitions


def test_plan_reuses_all_four_entity_types_and_existing_reference_levels():
    # Every natural key must be declared by an existing seed, with substantial room for inherited-only metadata.
    validate_definitions()
    plan = decisions()
    assert plan == decisions() and len(plan) == 50
    assert Counter(item.kind.value for item in plan) == {
        "DATA_ASSET": 22,
        "CRITICAL_DATA_ELEMENT": 12,
        "DATA_PRODUCT": 10,
        "TAG": 6,
    }
    assert Counter(item.code for item in plan) == {
        "PUBLIC": 4,
        "INTERNAL": 17,
        "CONFIDENTIAL": 21,
        "HIGHLY_CONFIDENTIAL": 8,
    }
    assert (
        len({item.scope[0] for item in plan if item.kind == "CRITICAL_DATA_ELEMENT"})
        == 10
    )
    assert all(item.reason and not item.name.isnumeric() for item in plan)


@pytest.mark.parametrize(
    "args, message",
    [
        ([], "Re-run with --confirm"),
        (["--confirm", "--development-database", "other"], "does not match"),
    ],
)
def test_cli_acknowledges_database_before_connecting(monkeypatch, args, message):
    # A typo or omitted confirmation cannot open a database connection or begin demo writes.
    monkeypatch.setattr(
        seed, "engine", SimpleNamespace(url=SimpleNamespace(database="demo"))
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "seed_classifications",
            "--development-database",
            "demo",
            "--administrator-username",
            "operator",
            *args,
        ],
    )
    factory = MagicMock()
    monkeypatch.setattr(seed, "SessionLocal", factory)
    with pytest.raises(SystemExit, match=message):
        seed.main()
    factory.assert_not_called()


def test_production_rejected_before_resolving_accounts(monkeypatch):
    # Trusted seed operations never become a production data initialization mechanism.
    monkeypatch.setattr(seed, "application_environment", lambda: "PRODUCTION")
    db = MagicMock()
    with pytest.raises(RuntimeError, match="production"):
        seed.seed_classifications(db, "operator")
    db.scalar.assert_not_called()


def test_missing_fixed_levels_fail_without_reinitializing_reference_data():
    # Reference values belong to migrations; a demo command cannot silently repair a damaged reference catalogue.
    from app.users.model import User

    db = MagicMock()
    db.scalar.return_value = User(
        id=1, username="existing-test-admin", role="admin", is_disabled=False
    )
    db.scalars.return_value = []
    with pytest.raises(RuntimeError, match="reference-data migrations"):
        seed.seed_classifications(db, "existing-test-admin")
    db.add.assert_not_called()


def test_disabled_operator_cannot_seed_decisions():
    # Existing disabled administrators remain disabled and receive no alternate seed authority.
    from app.users.model import User

    db = MagicMock()
    db.scalar.return_value = User(
        id=1, username="disabled-test-admin", role="admin", is_disabled=True
    )
    with pytest.raises(RuntimeError, match="existing enabled administrator"):
        seed.seed_classifications(db, "disabled-test-admin")
    db.add.assert_not_called()


def test_ambiguous_natural_identity_is_not_silently_skipped():
    # Missing dependencies are recoverable, but duplicate natural identities require an explicit operator repair.
    db = MagicMock()
    db.scalars.return_value = [101, 102]
    with pytest.raises(RuntimeError, match="Ambiguous classification seed target"):
        seed.resolve_target(db, next(d for d in decisions() if d.kind == "TAG"))


def test_integrated_technical_phase_rejects_production_before_any_writes(monkeypatch):
    # Supplying the classification option cannot seed technical metadata first and fail only afterwards.
    from scripts import seed_unity_catalog_demo as technical

    monkeypatch.setattr(technical, "application_environment", lambda: "PRODUCTION")
    monkeypatch.setattr(
        "sys.argv",
        [
            "seed_technical",
            "--database-name",
            "demo",
            "--confirm",
            "--classification-administrator-username",
            "operator",
        ],
    )
    factory = MagicMock()
    monkeypatch.setattr(technical, "SessionLocal", factory)
    with pytest.raises(SystemExit, match="production"):
        technical.main()
    factory.assert_not_called()
