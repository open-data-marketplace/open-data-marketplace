"""Asset history upgrades are additive and downgrade deliberately discards snapshots."""

import pytest
from alembic import command
from sqlalchemy import Connection, insert, inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.assets.history_model import AssetHistory
from app.assets.model import Asset, AssetType
from app.audit.coverage import COVERAGE, Coverage
from app.source_systems.model import SourceSystem
from tests.conftest import isolated_catalogue


def _asset(connection: Connection, source_id: int | None, name: str) -> int:
    # Construct only catalogue state, without using any mutation service under test.
    kind = connection.scalar(select(AssetType.id).where(AssetType.code == "table"))
    identity = connection.scalar(
        insert(Asset.__table__)
        .values(name=name, asset_type_id=kind, source_system_id=source_id)
        .returning(Asset.id)
    )
    assert identity is not None
    return identity


def _source(connection: Connection, code: str) -> int:
    # Distinct Sources let purge tests prove exact Asset ownership, not scan provenance.
    identity = connection.scalar(
        insert(SourceSystem.__table__)
        .values(code=code, name=code, source_type="other")
        .returning(SourceSystem.id)
    )
    assert identity is not None
    return identity


def _history_values(asset_id: int, revision: int = 1) -> dict[str, object]:
    # System attribution intentionally needs no live user or scan-run foreign key.
    return {
        "asset_id": asset_id,
        "revision_number": revision,
        "previous_state_json": {"schema_version": 1, "asset": {"name": "Before"}},
        "changed_fields_json": {
            "/asset/name": {
                "old_present": True,
                "new_present": True,
                "old": "Before",
                "new": "After",
            }
        },
        "change_source": "scan",
        "change_category": "technical_metadata",
        "actor_kind": "system",
        "actor_id": "source-system-scanner",
        "operation_id": "history-fixture",
        "scan_run_id": 2147483647,
        "provenance_json": {},
    }


def test_history_alignment_and_populated_downgrade_rejection():
    # Start at the actual previously deployed head, preserving unrelated catalogue rows.
    with isolated_catalogue("_asset_history_test", migrate=False) as (engine, config):
        command.upgrade(config, "head")
        with engine.begin() as connection:
            source_id = _source(connection, "retained")
            asset_id = _asset(connection, source_id, "Retained catalogue")
        command.upgrade(config, "head")
        command.check(config)
        reflected = inspect(engine)
        columns = reflected.get_columns("asset_history")
        assert [column["name"] for column in columns] == list(
            AssetHistory.__table__.c.keys()
        )
        assert [column["name"] for column in columns][-2:] == [
            "created_at",
            "updated_at",
        ]
        assert all(
            not column["nullable"] and column["default"] for column in columns[-2:]
        )
        foreign_keys = reflected.get_foreign_keys("asset_history")
        assert len(foreign_keys) == 1
        assert foreign_keys[0]["name"] == "fk_asset_history_asset"
        assert foreign_keys[0].get("options", {}).get("ondelete") == "RESTRICT"
        assert {index["name"] for index in reflected.get_indexes("asset_history")} >= {
            "uq_asset_history_asset_revision",
            "ix_asset_history_asset_created",
            "ix_asset_history_actor",
            "ix_asset_history_scan_run",
            "ix_asset_history_source_created",
        }
        assert COVERAGE["asset_history"].coverage is Coverage.EXCLUDED
        with engine.begin() as connection:
            # Upgrade never manufactures history for existing Assets.
            assert connection.scalar(text("SELECT count(*) FROM asset_history")) == 0
            connection.execute(
                insert(AssetHistory.__table__).values(**_history_values(asset_id))
            )
            definition = connection.scalar(
                text(
                    "SELECT indexdef FROM pg_indexes WHERE schemaname=current_schema() "
                    "AND indexname='ix_asset_history_asset_created'"
                )
            )
            assert definition and "created_at DESC, id DESC" in definition
        with pytest.raises(RuntimeError, match="Cannot downgrade the baseline"):
            command.downgrade(config, "base")
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM asset_history")) == 1
            assert (
                connection.scalar(select(Asset.name).where(Asset.id == asset_id))
                == "Retained catalogue"
            )
        command.check(config)


def test_history_constraints_reject_invalid_contracts(migration_catalogue):
    # Savepoints keep every invalid insertion independent of earlier constraint failures.
    engine, _ = migration_catalogue
    with engine.begin() as connection:
        asset_id = _asset(connection, _source(connection, "constraints"), "Contracts")
        connection.execute(
            insert(AssetHistory.__table__).values(**_history_values(asset_id))
        )
        invalid = [
            {"revision_number": 0},
            {"revision_number": 1},
            {"schema_version": 0},
            {"previous_state_json": []},
            {"previous_state_json": {}},
            {"previous_state_json": {"schema_version": 2}},
            {"previous_state_json": {"schema_version": "1"}},
            {"changed_fields_json": {}},
            {"changed_fields_json": []},
            {"provenance_json": []},
            {"change_source": "ui"},
            {"change_source": "USER"},
            {"change_category": "unknown"},
            {"change_category": "LIFECYCLE"},
            {"actor_kind": "user", "actor_id": "4"},
            {"actor_kind": "system", "actor_id": "unregistered"},
            {"actor_kind": "system", "actor_id": "SOURCE-SYSTEM-SCANNER"},
            {"actor_kind": "assistant", "actor_id": "marketplace-assistant"},
            {"actor_kind": "system", "user_id": 4},
            {"operation_id": ""},
        ]
        for overrides in invalid:
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    insert(AssetHistory.__table__).values(
                        **{**_history_values(asset_id, 2), **overrides}
                    )
                )
        # Audit-compatible user and assistant attribution survives principal cleanup.
        for revision, actor in enumerate(
            (
                {"actor_kind": "user", "actor_id": "42", "user_id": 42},
                {
                    "actor_kind": "assistant",
                    "actor_id": "marketplace-assistant",
                    "on_behalf_of_user_id": 42,
                },
                {"actor_kind": "agent", "actor_id": "43", "agent_id": 43},
                {"actor_kind": "application", "actor_id": "44", "application_id": 44},
            ),
            2,
        ):
            connection.execute(
                insert(AssetHistory.__table__).values(
                    **{**_history_values(asset_id, revision), **actor}
                )
            )
