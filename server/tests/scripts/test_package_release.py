"""Release packaging must retain lock selection and never borrow ambient dependencies."""

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from scripts import package_release, validate_release


@pytest.fixture
def source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    for folder in ("app", "scripts", "migrations", "certificates"):
        (root / folder).mkdir()
    for filename in ("alembic.ini", "pyproject.toml", "uv.lock", "README.md"):
        (root / filename).write_text("fixture")
    (root / ".env").write_text("private")
    (root / "app/.env").write_text("private")
    (root / "app/contract.json").write_text("{}")
    (root / "certificates/root.pem").write_text("approved CA fixture")
    monkeypatch.setattr(package_release, "PROJECT", root)
    return root


def test_two_builds_match_and_preserve_lock_runtime_selection(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[list[str], dict]] = []

    def run(arguments, **kwargs):
        calls.append((arguments, kwargs))
        if arguments[:3] == ["uv", "pip", "sync"]:
            target = Path(arguments[arguments.index("--target") + 1])
            metadata = target / "example-1.0.dist-info"
            metadata.mkdir(parents=True)
            (metadata / "METADATA").write_text("Name: Example\nVersion: 1.0\n")
        return subprocess.CompletedProcess(arguments, 0)

    monkeypatch.setattr(package_release.shutil, "which", lambda _: "uv")
    monkeypatch.setattr(package_release.subprocess, "run", run)
    monkeypatch.setenv("SSL_CERT_FILE", "/approved/roots.pem")
    monkeypatch.setenv("UV_DEFAULT_INDEX", "https://unapproved.example/simple")
    outputs = [tmp_path / "one", tmp_path / "two"]
    for output in outputs:
        package_release.build(output, ["model-runtime"])
    assert (outputs[0] / "dependency-manifest.json").read_bytes() == (
        outputs[1] / "dependency-manifest.json"
    ).read_bytes()
    assert (outputs[0] / "uv.lock").read_bytes() == (source / "uv.lock").read_bytes()
    assert not (outputs[0] / ".env").exists()
    assert not (outputs[0] / "app/.env").exists()
    assert (outputs[0] / "app/contract.json").exists()
    assert not (outputs[0] / "certificates").exists()
    for arguments, kwargs in calls:
        assert kwargs["check"] is True
        if arguments[:2] == ["uv", "export"]:
            assert (
                kwargs["cwd"]
                == Path(arguments[arguments.index("--output-file") + 1]).parent
            )
            assert {
                "--locked",
                "--offline",
                "--no-default-groups",
                "--no-emit-project",
            } <= set(arguments)
            assert arguments[arguments.index("--extra") + 1] == "model-runtime"
            assert arguments[arguments.index("--format") + 1] == "pylock.toml"
            assert kwargs["env"]["SSL_CERT_FILE"] == "/approved/roots.pem"
            assert "UV_DEFAULT_INDEX" not in kwargs["env"]
        elif arguments[:3] == ["uv", "pip", "sync"]:
            assert {"--require-hashes", "--only-binary", ":all:"} <= set(arguments)
            assert arguments[-1].endswith("pylock.runtime.toml")


@pytest.mark.parametrize("failed_step", [1, 2, 3])
def test_failed_export_install_or_validation_does_not_publish(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failed_step: int
) -> None:
    run = MagicMock()
    run.side_effect = [
        *[subprocess.CompletedProcess([], 0) for _ in range(failed_step - 1)],
        subprocess.CalledProcessError(1, ["failed-step"]),
    ]
    monkeypatch.setattr(package_release.subprocess, "run", run)
    output = tmp_path / "artifact"
    with pytest.raises(subprocess.CalledProcessError):
        package_release.build(output, [])
    assert not output.exists()
    assert not list(tmp_path.glob("marketplace-release-*"))


def test_staged_output_is_not_replaced(source: Path, tmp_path: Path) -> None:
    output = tmp_path / "artifact"
    output.mkdir()
    (output / "retained").write_text("staged")
    with pytest.raises(ValueError, match="already exists"):
        package_release.build(output, [])
    assert (output / "retained").read_text() == "staged"


def test_package_downloads_cannot_bypass_tls(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UV_INSECURE_HOST", "files.pythonhosted.org")
    with pytest.raises(ValueError, match="TLS verification must remain enabled"):
        package_release.build(tmp_path / "artifact", [])


def test_isolated_validation_cannot_import_ambient_dependency(
    tmp_path: Path,
) -> None:
    root = tmp_path / "artifact"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts/validate_release.py").write_text(
        "import alembic\nraise AssertionError('borrowed ambient Alembic')\n"
    )
    # Alembic is installed in the test interpreter but absent from this artifact.
    with pytest.raises(subprocess.CalledProcessError):
        validate_release.validate(root, False)


def test_offline_artifact_validation_supplies_disposable_database_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Import validation must succeed with no dotenv file and no operator database configuration.
    root = tmp_path / "artifact"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts/validate_release.py").write_text(
        "import os\n"
        "assert os.environ['ENV'] == 'DEVELOPMENT'\n"
        "assert os.environ['DB_HOST'] == '127.0.0.1'\n"
        "assert os.environ['DB_NAME'] == 'artifact_check'\n"
        "assert os.environ['DB_USER'] == 'artifact_check'\n"
        "assert os.environ['PYTHON_DOTENV_DISABLED'] == '1'\n"
    )
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv("DB_HOST", "operator.example.test")
    monkeypatch.delenv("DB_USER", raising=False)
    validate_release.validate(root, False)
    assert os.environ["DB_HOST"] == "operator.example.test"


@pytest.mark.parametrize("extra", [None, "model-runtime"])
def test_real_offline_exports_are_deterministic_and_retain_platform_sources(
    tmp_path: Path, extra: str | None
) -> None:
    uv = shutil.which("uv")
    assert uv is not None
    outputs = [tmp_path / "pylock.one.toml", tmp_path / "pylock.two.toml"]
    project = Path(__file__).resolve().parents[2]
    for output in outputs:
        arguments = [
            uv,
            "export",
            "--locked",
            "--offline",
            "--no-config",
            "--default-index",
            "https://pypi.org/simple",
            "--no-default-groups",
            "--no-emit-project",
            "--no-header",
            "--no-annotate",
            "--format",
            "pylock.toml",
            "--output-file",
            str(output),
            "--python",
            sys.executable,
            "--no-python-downloads",
        ]
        if extra:
            arguments.extend(["--extra", extra])
        environment = {
            k: v for k, v in os.environ.items() if not k.startswith("UV_INDEX")
        }
        subprocess.run(
            arguments,
            cwd=project,
            env=environment,
            check=True,
            stdout=subprocess.DEVNULL,
        )
    assert outputs[0].read_bytes() == outputs[1].read_bytes()
    packages = tomllib.loads(outputs[0].read_text())["packages"]
    assert not {"pytest", "ruff", "pyright", "server"} & {p["name"] for p in packages}
    if extra:
        cpu = next(
            p
            for p in packages
            if p["name"] == "torch" and p["version"].endswith("+cpu")
        )
        assert cpu["index"] == "https://download.pytorch.org/whl/cpu"
        assert all("pytorch.org/" in wheel["url"] for wheel in cpu["wheels"])
    else:
        assert "torch" not in {p["name"] for p in packages}
