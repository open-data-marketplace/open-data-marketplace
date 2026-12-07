"""Seed transactions must carry authority without pytest's automatic seed identity."""

import importlib
from datetime import UTC, datetime
from unittest.mock import MagicMock, Mock

import pytest
from sqlalchemy.orm import Session

from app.audit.context import current_audit_context
from app.audit.service import collect_changes


class CheckedSeedContext(Exception):
    """Stop before database access once the transaction's attribution is verified."""


@pytest.fixture
def seed_db() -> MagicMock:
    # A CLI session starts empty; no ORM fixture listener can supply a missing identity.
    db = MagicMock(spec=Session)
    db.__enter__.return_value = db
    db.info = {}
    db.new = []
    db.dirty = []
    db.deleted = []

    def check_context(*args, **kwargs):
        context = current_audit_context(db)
        assert context is not None, "Seed transaction has no trusted audit context"
        assert context.actor_kind == "system"
        assert context.actor_id == "seed-loader"
        assert context.source == "system"
        raise CheckedSeedContext

    for method in ("scalar", "scalars", "execute", "connection", "get", "get_one"):
        getattr(db, method).side_effect = check_context
    return db


@pytest.mark.parametrize(
    "module",
    [
        "seed_reference_data",
        "seed_unity_catalog_demo",
        "seed_unity_catalog_demo_lineage",
        "seed_application_domains_and_daps",
        "seed_dap_technical_assets",
        "seed_domain_data_products",
        "seed_domain_data_product_terms",
        "seed_domain_data_quality",
        "seed_domain_data_quality_history",
        "seed_demo_user_activity",
    ],
)
def test_seed_binds_context_before_database_work(
    module: str, seed_db: MagicMock
) -> None:
    # Every standalone synthetic-data phase binds its own trusted seed identity.
    script = importlib.import_module(f"scripts.{module}")
    with pytest.raises(CheckedSeedContext):
        script.seed(seed_db)


def test_reference_products_bind_context(seed_db: MagicMock) -> None:
    # The reference runner opens a separate transaction for Product allocation.
    from scripts.seed_data_products import seed_products

    with pytest.raises(CheckedSeedContext):
        seed_products(seed_db, "marketplace", 1)


def test_reference_product_scan_binds_context(seed_db: MagicMock) -> None:
    # Standalone Product refresh must attribute its queued scan independently of bootstrap.
    from scripts.seed_data_products import refresh_source

    with pytest.raises(CheckedSeedContext):
        refresh_source("marketplace", factory=lambda: seed_db)


def test_quality_history_binds_context(seed_db: MagicMock) -> None:
    # The quality CLI owns the transaction, but its reusable writer owns seed attribution.
    from scripts.seed_data_quality import seed_data_quality

    with pytest.raises(CheckedSeedContext):
        seed_data_quality(seed_db, "marketplace", reference_time=datetime.now(UTC))


def test_reference_user_creation_passes_real_audit_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Reproduce the CLI's first User flush without fixture attribution or database writes.
    from scripts import seed_reference_data

    with Session() as db:
        db.info["audit_strict"] = True
        monkeypatch.setattr(db, "scalars", Mock(return_value=[]))
        monkeypatch.setattr(
            seed_reference_data, "hash_password", Mock(return_value="test")
        )

        def before_database_access(*args, **kwargs):
            context = current_audit_context(db)
            assert context is not None
            assert context.actor_id == "seed-loader"
            assert {row.__tablename__ for row in db.new} == {"users"}
            raise CheckedSeedContext

        monkeypatch.setattr(db, "connection", before_database_access)
        monkeypatch.setattr(db, "flush", lambda: collect_changes(db, None, None))
        with pytest.raises(CheckedSeedContext):
            seed_reference_data.seed(db)
