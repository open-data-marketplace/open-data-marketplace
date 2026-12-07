"""Keep corporate installation separate from the shared dependency definitions."""

import json
import os
import subprocess
import tomllib
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import pytest

from scripts import install_from_index as installer


def test_shared_dependency_files_keep_public_registry_urls() -> None:
    # Prevent a developer's mirror configuration from becoming the shared default.
    root = Path(__file__).resolve().parents[3]
    project = tomllib.loads((root / "server/pyproject.toml").read_text())
    uv_config = project.get("tool", {}).get("uv", {})
    # The explicit official CPU wheel source is package-scoped, never a mirror
    # or a replacement for the shared public PyPI default.
    cpu_index = "https://download.pytorch.org/whl/cpu"
    assert uv_config.get("index") == [
        {"name": "pytorch-cpu", "url": cpu_index, "explicit": True}
    ]
    assert uv_config.get("sources") == {
        "torch": [{"index": "pytorch-cpu", "marker": "sys_platform == 'linux'"}]
    }
    assert not uv_config.get("publish-url")
    lock = tomllib.loads((root / "server/uv.lock").read_text())
    for package in lock["package"]:
        registry = package.get("source", {}).get("registry")
        if registry:
            assert registry == (
                cpu_index
                if package["name"] == "torch" and package["version"].endswith("+cpu")
                else "https://pypi.org/simple"
            )
        artifacts = package.get("wheels", []) + (
            [package["sdist"]] if "sdist" in package else []
        )
        for artifact in artifacts:
            parsed = urlsplit(artifact["url"])
            assert parsed.username is None and parsed.password is None
            assert parsed.hostname in (
                {"download.pytorch.org", "download-r2.pytorch.org"}
                if registry == cpu_index
                else {"files.pythonhosted.org"}
            )
    for name in ("package-lock.json", "client/package-lock.json"):
        npm_lock = json.loads((root / name).read_text())
        for package in npm_lock["packages"].values():
            if resolved := package.get("resolved"):
                assert urlsplit(resolved).hostname == "registry.npmjs.org"


@pytest.mark.parametrize(
    "url",
    [
        "http://mirror.example/simple",
        "https://id:secret@mirror.example/simple",
        "https://mirror.example/simple?token=secret",
        "https://mirror.example/simple#secret",
    ],
)
def test_rejects_insecure_or_credential_bearing_urls(url: str) -> None:
    # Authentication must never become part of a command argument or shared URL.
    with pytest.raises(ValueError, match="HTTPS index URL"):
        installer.install(url)


def test_install_exports_offline_and_limits_downloads_to_the_selected_mirror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Existing machine overrides must not change the canonical export or add indexes.
    monkeypatch.setattr(installer, "PROJECT", tmp_path)
    monkeypatch.setenv("UV_DEFAULT_INDEX", "https://old.example/simple")
    monkeypatch.setenv("UV_INDEX", "https://extra.example/simple")
    monkeypatch.setenv("UV_EXTRA_INDEX_URL", "https://extra.example/simple")
    monkeypatch.setenv("UV_FIND_LINKS", "https://wheels.example/")
    monkeypatch.setenv("UV_INDEX_CORPORATE_USERNAME", "corporate-id")
    monkeypatch.setenv("UV_INDEX_CORPORATE_PASSWORD", "private-token")
    monkeypatch.setenv("HTTPS_PROXY", "http://approved-proxy.example:8080")
    with (
        patch.object(installer.shutil, "which", return_value="uv"),
        patch.object(installer.subprocess, "run") as run,
    ):
        installer.install("https://mirror.example/simple")

    export, venv, sync = run.call_args_list
    export_args = export.args[0]
    assert export_args[:2] == ["uv", "export"]
    assert {"--locked", "--offline", "--no-config", "--no-emit-project"} <= set(
        export_args
    )
    assert "--no-python-downloads" in export_args
    assert venv.args[0][:2] == ["uv", "venv"]
    assert "--no-python-downloads" in venv.args[0]
    assert sync.args[0][:3] == ["uv", "pip", "sync"]
    assert "corporate=https://mirror.example/simple" in sync.args[0]
    assert {"--require-hashes", "--only-binary", ":all:", "--no-config"} <= set(
        sync.args[0]
    )
    environment = sync.kwargs["env"]
    assert environment["UV_INDEX_CORPORATE_USERNAME"] == "corporate-id"
    assert environment["UV_INDEX_CORPORATE_PASSWORD"] == "private-token"
    assert environment["HTTPS_PROXY"] == "http://approved-proxy.example:8080"
    for key in ("UV_DEFAULT_INDEX", "UV_INDEX", "UV_EXTRA_INDEX_URL", "UV_FIND_LINKS"):
        assert key not in environment
    for call in run.call_args_list:
        assert "private-token" not in " ".join(call.args[0])
        assert call.kwargs["check"] is True
    assert not Path(sync.args[0][-1]).exists()


def test_noninteractive_install_requires_ci_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Unattended jobs must fail clearly instead of prompting or exposing a token.
    monkeypatch.delenv("UV_INDEX_CORPORATE_USERNAME", raising=False)
    monkeypatch.delenv("UV_INDEX_CORPORATE_PASSWORD", raising=False)
    with (
        patch.object(installer.shutil, "which", return_value="uv"),
        patch.object(installer.sys.stdin, "isatty", return_value=False),
        patch.object(installer.subprocess, "run") as run,
        pytest.raises(ValueError, match="CI secrets"),
    ):
        installer.install("https://mirror.example/simple")
    run.assert_not_called()


def test_keyring_password_is_read_without_exposing_it_in_command_arguments() -> None:
    result = subprocess.CompletedProcess(
        args=["keyring", "get", installer.KEYRING_SERVICE, "corporate-id"],
        returncode=0,
        stdout="private-token\n",
    )
    with patch.object(installer.subprocess, "run", return_value=result) as run:
        password = installer._read_keyring_password("corporate-id", "keyring")

    assert password == "private-token"
    assert run.call_args.args[0] == [
        "keyring",
        "get",
        "marketplace-package-index",
        "corporate-id",
    ]
    assert run.call_args.kwargs["capture_output"] is True
    assert "private-token" not in " ".join(run.call_args.args[0])


def test_missing_keyring_credential_fails_with_setup_guidance() -> None:
    result = subprocess.CompletedProcess(
        args=["keyring", "get", installer.KEYRING_SERVICE, "corporate-id"],
        returncode=1,
        stdout="",
    )
    with (
        patch.object(installer.subprocess, "run", return_value=result),
        pytest.raises(ValueError, match="No package index token was found"),
    ):
        installer._read_keyring_password("corporate-id", "keyring")


def test_failed_export_stops_before_creating_or_syncing_environment() -> None:
    # A stale lockfile or unavailable export must not cause a partial new installation.
    with (
        patch.dict(
            os.environ,
            {
                "UV_INDEX_CORPORATE_USERNAME": "corporate-id",
                "UV_INDEX_CORPORATE_PASSWORD": "private-token",
            },
        ),
        patch.object(installer.shutil, "which", return_value="uv"),
        patch.object(
            installer.subprocess,
            "run",
            side_effect=subprocess.CalledProcessError(1, ["uv", "export"]),
        ) as run,
        pytest.raises(subprocess.CalledProcessError),
    ):
        installer.install("https://mirror.example/simple")
    assert run.call_count == 1
