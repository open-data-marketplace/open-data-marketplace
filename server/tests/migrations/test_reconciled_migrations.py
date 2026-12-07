"""Fresh installations retain the grouped baseline as the only migration history."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def test_single_head_has_five_grouped_baseline_revisions() -> None:
    # Retired development branches cannot accidentally become active deployment paths.
    root = Path(__file__).resolve().parents[2]
    scripts = ScriptDirectory.from_config(Config(str(root / "alembic.ini")))
    expected = {
        "pg_0001_core_schema": None,
        "pg_0002_catalogue_schema": "pg_0001_core_schema",
        "pg_0003_relationship_constraints": "pg_0002_catalogue_schema",
        "pg_0004_database_protections": "pg_0003_relationship_constraints",
        "pg_0005_reference_data": "pg_0004_database_protections",
    }
    revisions = list(scripts.walk_revisions())
    assert {
        revision.revision: revision.down_revision for revision in revisions
    } == expected
    assert all(
        not revision.dependencies and not revision.branch_labels
        for revision in revisions
    )
    assert scripts.get_bases() == ["pg_0001_core_schema"]
    assert scripts.get_heads() == ["pg_0005_reference_data"]
    assert len(list((root / "migrations" / "versions").glob("*.py"))) == len(expected)
