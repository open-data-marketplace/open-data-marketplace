"""Publication walkthrough preparation must not mutate unintended databases or expose credentials."""

import shutil
import stat
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy.engine import make_url

from scripts import prepare_product_publication_ui as fixtures


@pytest.fixture
def private_directory() -> Iterator[Path]:
    # File tests use only their own ignored repository directory, never shared manifests or temporary directories.
    path = fixtures.SERVER / "test-results" / f"publication-script-test-{uuid4().hex}"
    path.mkdir(parents=True, mode=0o700)
    try:
        yield path
    finally:
        shutil.rmtree(path)


def configured_engine(
    monkeypatch: pytest.MonkeyPatch,
    *,
    database: str = "isolated_test",
    dialect: str = "postgresql",
    environment: str = "DEVELOPMENT",
) -> SimpleNamespace:
    # Safety tests intercept all connection attempts before any real database access.
    result = SimpleNamespace(
        url=make_url(f"postgresql+psycopg://localhost/{database}"),
        dialect=SimpleNamespace(name=dialect),
        connect=MagicMock(),
    )
    monkeypatch.setattr(fixtures, "engine", result)
    monkeypatch.setattr(fixtures, "application_environment", lambda: environment)
    return result


@pytest.mark.parametrize(
    "database,configured,dialect,environment",
    [
        ("marketplace", "marketplace", "postgresql", "DEVELOPMENT"),
        ("production", "production", "postgresql", "DEVELOPMENT"),
        ("isolated_test", "another_test", "postgresql", "DEVELOPMENT"),
        ("isolated_test", "isolated_test", "postgresql", "PRODUCTION"),
        ("isolated_test", "isolated_test", "sqlite", "DEVELOPMENT"),
        ("isolated_test", "isolated_test", "mysql", "DEVELOPMENT"),
        ("isolated-test", "isolated-test", "postgresql", "DEVELOPMENT"),
        ("", "isolated_test", "postgresql", "DEVELOPMENT"),
    ],
)
def test_unsafe_database_is_rejected_before_connection_or_file_creation(
    monkeypatch: pytest.MonkeyPatch,
    private_directory: Path,
    database: str,
    configured: str,
    dialect: str,
    environment: str,
) -> None:
    # Neither a test-like name nor a CLI selection may bypass production, dialect or exact-schema checks.
    engine = configured_engine(
        monkeypatch, database=configured, dialect=dialect, environment=environment
    )
    path = private_directory / "credentials.json"
    with pytest.raises(RuntimeError):
        fixtures.prepare(database, path)
    engine.connect.assert_not_called()
    assert not path.exists()


def test_explicit_matching_isolated_postgresql_database_is_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Authorized fixture preparation still requires an explicit database selection.
    engine = configured_engine(monkeypatch)
    fixtures.require_isolated_database("isolated_test")
    engine.connect.assert_not_called()


def test_repository_source_manifest_is_rejected_before_migration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A credential destination must not become a committable backend or frontend source file.
    engine = configured_engine(monkeypatch)
    with pytest.raises(RuntimeError):
        fixtures.prepare(
            "isolated_test", fixtures.SERVER / "scripts" / "credentials.json"
        )
    engine.connect.assert_not_called()


def test_private_manifest_permissions_and_exclusive_creation(
    private_directory: Path,
) -> None:
    # Manifest writes never replace prior credentials and always set owner-only read/write permissions.
    path = private_directory / "credentials.json"
    value = {"schema": "isolated_test", "users": {}}
    fixtures.write_manifest(path, value)
    original = path.read_bytes()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        fixtures.write_manifest(path, {"schema": "other_test"})
    assert path.read_bytes() == original


def test_manifest_symlink_does_not_change_target(private_directory: Path) -> None:
    # Symbolic links cannot redirect private credential reads or overwrite another manifest.
    target = private_directory / "target.json"
    target.write_text('{"schema":"isolated_test"}')
    original = target.read_bytes()
    link = private_directory / "link.json"
    link.symlink_to(target)
    with pytest.raises(RuntimeError):
        fixtures.private_manifest_path(link)
    with pytest.raises(OSError):
        fixtures.read_manifest(link, "isolated_test")
    with pytest.raises(FileExistsError):
        fixtures.write_manifest(link, {})
    assert target.read_bytes() == original


def test_nonregular_manifest_is_rejected_without_blocking(
    private_directory: Path,
) -> None:
    # Directories are not usable credential manifests.
    with pytest.raises(RuntimeError):
        fixtures.read_manifest(private_directory, "isolated_test")


def test_other_schema_manifest_is_rejected_before_migration(
    monkeypatch: pytest.MonkeyPatch, private_directory: Path
) -> None:
    # An existing manifest can only be reused with its own explicit test database.
    engine = configured_engine(monkeypatch)
    path = private_directory / "credentials.json"
    fixtures.write_manifest(path, {"schema": "other_test"})
    with pytest.raises(RuntimeError):
        fixtures.prepare("isolated_test", path)
    engine.connect.assert_not_called()


def test_invalid_manifest_error_does_not_echo_content(private_directory: Path) -> None:
    # Parse failures report only a safe diagnostic, not credential-containing input.
    path = private_directory / "credentials.json"
    path.write_text("private-content-that-must-not-appear-in-errors")
    with pytest.raises(RuntimeError) as raised:
        fixtures.read_manifest(path, "isolated_test")
    assert "private-content" not in str(raised.value)


def test_reuse_preserves_manifest_bytes_ids_and_extra_metadata(
    monkeypatch: pytest.MonkeyPatch, private_directory: Path
) -> None:
    # Reusing browser fixtures applies Alembic normally but never seeds again or rewrites a verified manifest.
    engine = configured_engine(monkeypatch)
    path = private_directory / "credentials.json"
    previous = {
        "schema": "isolated_test",
        "products": {"steward_v1": 1},
        "caller_extra": {"keep": True},
    }
    fixtures.write_manifest(path, previous)
    original = path.read_bytes()
    db = MagicMock()
    sessions = MagicMock()
    sessions.return_value.__enter__.return_value = db
    verifier, seed, write, upgrade = Mock(), Mock(), Mock(), Mock()
    monkeypatch.setattr(fixtures, "SessionLocal", sessions)
    monkeypatch.setattr(fixtures, "verify_existing_manifest", verifier)
    monkeypatch.setattr(fixtures, "seed", seed)
    monkeypatch.setattr(fixtures, "write_manifest", write)
    monkeypatch.setattr(fixtures.command, "upgrade", upgrade)
    assert fixtures.prepare("isolated_test", path) == previous
    verifier.assert_called_once_with(db, previous)
    seed.assert_not_called()
    write.assert_not_called()
    assert path.read_bytes() == original
    upgrade.assert_called_once()
    config, revision = upgrade.call_args.args
    assert revision == "head"
    assert (
        config.attributes["connection"]
        is engine.connect.return_value.__enter__.return_value
    )


def test_cli_requires_explicit_database_and_manifest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Missing safety arguments fail before fixture preparation.
    prepare = Mock()
    monkeypatch.setattr(fixtures, "prepare", prepare)
    monkeypatch.setattr("sys.argv", ["prepare-product-publication-ui"])
    with pytest.raises(SystemExit) as raised:
        fixtures.main()
    assert raised.value.code == 2
    prepare.assert_not_called()


def test_cli_never_prints_exception_credentials(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Service failures may contain sensitive values; the command returns a fixed safe failure message.
    monkeypatch.setattr(
        "sys.argv",
        [
            "prepare-product-publication-ui",
            "--database",
            "isolated_test",
            "--manifest",
            "test-results/credentials.json",
        ],
    )
    monkeypatch.setattr(
        fixtures, "prepare", Mock(side_effect=ValueError("private-input"))
    )
    with pytest.raises(SystemExit) as raised:
        fixtures.main()
    assert "private-input" not in str(raised.value)
    captured = capsys.readouterr()
    assert "private-input" not in captured.out + captured.err
