import asyncio
import json
import multiprocessing
import os
import subprocess
import sys
import time
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from multiprocessing.synchronize import Event
from pathlib import Path
from threading import Event as ThreadEvent
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from filelock import FileLock
from pydantic import ValidationError

from app.semantic_index.model_runtime.cli import main
from app.semantic_index.model_runtime.downloader import (
    HuggingFaceSnapshotClient,
    ModelDownloader,
)
from app.semantic_index.model_runtime.exceptions import ModelError, ModelErrorCode
from app.semantic_index.model_runtime.lifecycle import model_lifespan
from app.semantic_index.model_runtime.manager import EmbeddingModelManager
from app.semantic_index.model_runtime.registry import settings_for_active_model
from app.semantic_index.model_runtime.runtime import TransformersRuntime
from app.semantic_index.model_runtime.schemas import (
    IN_PROGRESS,
    MANIFEST,
    REQUIRED_FILES,
    EmbeddingModelState,
    ModelManifest,
)
from app.semantic_index.model_runtime.settings import (
    REPOSITORY_ROOT,
    EmbeddingModelSettings,
    embedding_model_settings,
)
from app.semantic_index.model_runtime.validator import ModelArtifactValidator

REVISION = "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"


class FakeRuntime:
    def __init__(self) -> None:
        self.loaded = False
        self.loads = 0
        self.unloads = 0
        self.fail = False
        self.device: str | None = None
        self.path: Path | None = None

    def validate_artifact(self, path: Path, settings: EmbeddingModelSettings) -> None:
        config = json.loads((path / "config.json").read_text())
        if config.get("hidden_size") != settings.expected_dimensions:
            raise ModelError(ModelErrorCode.MISMATCH)

    def load(self, path: Path, settings: EmbeddingModelSettings) -> None:
        time.sleep(0.01)
        self.loads += 1
        if self.fail:
            raise RuntimeError("private-token=must-not-appear")
        self.path, self.device, self.loaded = path, settings.device, True

    def unload(self) -> None:
        self.unloads += 1
        self.loaded = False

    def is_loaded(self) -> bool:
        return self.loaded

    def runtime_version(self) -> str:
        return "test"


def artifact_files(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    for name in REQUIRED_FILES:
        (path / name).write_text("fixture")
    (path / "config.json").write_text(
        json.dumps(
            {
                "model_type": "qwen3",
                "hidden_size": 1024,
                "max_position_embeddings": 32768,
            }
        )
    )
    (path / "tokenizer_config.json").write_text("{}")


def install_fixture(settings: EmbeddingModelSettings) -> None:
    artifact_files(settings.path)
    (settings.path / MANIFEST).write_text(
        ModelManifest(
            model_id=settings.model_id,
            model_revision=REVISION,
            download_completed_at=datetime.now(UTC),
        ).model_dump_json()
    )


class FakeClient:
    def __init__(self) -> None:
        self.calls = 0
        self.revision: str | None = None
        self.fail = False
        self.invalid = False

    def download(self, settings: EmbeddingModelSettings, destination: Path) -> None:
        assert (destination / IN_PROGRESS).is_file()
        assert not settings.path.exists()
        self.calls += 1
        self.revision = settings.revision
        time.sleep(0.02)
        artifact_files(destination)
        if self.fail:
            raise ModelError(ModelErrorCode.DOWNLOAD)
        if self.invalid:
            (destination / "model.safetensors").unlink()


@pytest.fixture
def settings(tmp_path: Path) -> EmbeddingModelSettings:
    return EmbeddingModelSettings(
        revision=REVISION,
        path=tmp_path / "model",
        cache_dir=tmp_path / "cache",
        download_enabled=True,
        local_files_only=False,
        lock_timeout_seconds=0.15,
    )


def make_manager(
    settings: EmbeddingModelSettings,
) -> tuple[EmbeddingModelManager, FakeRuntime, FakeClient]:
    runtime, client = FakeRuntime(), FakeClient()
    validator = ModelArtifactValidator(settings, runtime)
    return (
        EmbeddingModelManager(
            settings, runtime, ModelDownloader(settings, validator, client)
        ),
        runtime,
        client,
    )


def test_settings_are_stable_and_lazy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    defaults = EmbeddingModelSettings()
    assert defaults.path == REPOSITORY_ROOT / "models/qwen3-embedding-0.6b"
    assert not defaults.download_enabled and defaults.local_files_only
    assert not defaults.load_on_startup
    assert defaults.revision is None
    assert defaults.max_input_tokens == 32768
    assert (
        EmbeddingModelSettings(path=tmp_path / "mounted").path == tmp_path / "mounted"
    )
    manager, runtime, client = make_manager(defaults)
    assert manager.get_state() == EmbeddingModelState.NOT_CHECKED
    assert manager.readiness() == "not_loaded"
    assert client.calls == runtime.loads == 0


@pytest.mark.parametrize(
    "values",
    [
        {"download_enabled": True},
        {"download_enabled": True, "revision": REVISION},
        {"revision": "main"},
        {"revision": "latest"},
        {"expected_dimensions": 0},
        {"expected_dimensions": 512},
        {"runtime": "unverified"},
        {"device": "mps"},
        {"max_input_tokens": 32769},
        {"download_timeout_seconds": 0},
        {"path": "../escape"},
        {"path": "/"},
        {"path": "models/a", "cache_dir": "models/a/cache"},
    ],
)
def test_settings_reject_unsafe_values(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        EmbeddingModelSettings.model_validate(values)


def test_environment_errors_are_sanitized(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDDING_MODEL_DEVICE", "secret-do-not-print")
    with pytest.raises(ModelError) as error:
        embedding_model_settings()
    assert error.value.code == ModelErrorCode.CONFIGURATION
    assert "secret" not in str(error.value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("true", True),
        ('"true"', True),
        ("1", True),
        (" TRUE ", True),
        ("'true'", True),
        ('"1"', True),
        (" ' TrUe ' ", True),
        ("false", False),
        ('"false"', False),
        ("0", False),
        ("'0'", False),
    ],
)
def test_download_enabled_accepts_deployment_boolean_formats(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: bool
) -> None:
    # Environment configuration and direct model construction must normalize the same way.
    monkeypatch.setenv("EMBEDDING_MODEL_DOWNLOAD_ENABLED", value)
    monkeypatch.setenv("EMBEDDING_MODEL_REVISION", REVISION)
    monkeypatch.setenv("EMBEDDING_MODEL_LOCAL_FILES_ONLY", "false")
    assert embedding_model_settings().download_enabled is expected
    assert (
        EmbeddingModelSettings.model_validate(
            {
                "download_enabled": value,
                "revision": REVISION,
                "local_files_only": False,
            }
        ).download_enabled
        is expected
    )


@pytest.mark.parametrize(
    "value", ["treu", "secret-invalid-value", "2", '"true', 'true"', '""true""']
)
def test_invalid_download_enabled_remains_a_sanitized_configuration_error(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("EMBEDDING_MODEL_DOWNLOAD_ENABLED", value)
    with pytest.raises(ModelError) as error:
        embedding_model_settings()
    assert error.value.code == ModelErrorCode.CONFIGURATION
    assert "secret-invalid-value" not in str(error.value)


@pytest.mark.parametrize("value", ["true", '"true"', "1"])
@pytest.mark.parametrize(
    ("revision", "local_files_only"), [(None, False), (REVISION, True)]
)
def test_normalized_download_flag_cannot_bypass_download_policy(
    value: str, revision: str | None, local_files_only: bool
) -> None:
    with pytest.raises(
        ValidationError, match="downloads require a revision and online mode"
    ):
        EmbeddingModelSettings.model_validate(
            {
                "download_enabled": value,
                "revision": revision,
                "local_files_only": local_files_only,
            }
        )


@pytest.mark.parametrize(
    "fault, expected",
    [
        ("missing", ModelErrorCode.MISSING),
        ("empty_directory", ModelErrorCode.INVALID),
        ("missing_manifest", ModelErrorCode.INVALID),
        ("invalid_json", ModelErrorCode.INVALID),
        ("schema", ModelErrorCode.INVALID),
        ("model_id", ModelErrorCode.MISMATCH),
        ("revision", ModelErrorCode.MISMATCH),
        ("runtime", ModelErrorCode.INVALID),
        ("missing_file", ModelErrorCode.INVALID),
        ("empty_file", ModelErrorCode.INVALID),
        ("marker", ModelErrorCode.INVALID),
        ("escape", ModelErrorCode.INVALID),
        ("symlink", ModelErrorCode.INVALID),
        ("remote_code", ModelErrorCode.INVALID),
        ("dimensions", ModelErrorCode.MISMATCH),
    ],
)
@pytest.mark.parametrize("validate_runtime", [True, False])
def test_artifact_validation(
    settings: EmbeddingModelSettings,
    fault: str,
    expected: ModelErrorCode,
    validate_runtime: bool,
) -> None:
    if fault != "missing":
        install_fixture(settings)
        manifest = json.loads((settings.path / MANIFEST).read_text())
        if fault == "empty_directory":
            for item in settings.path.iterdir():
                item.unlink()
        elif fault == "missing_manifest":
            (settings.path / MANIFEST).unlink()
        elif fault == "invalid_json":
            (settings.path / MANIFEST).write_text("{")
        elif fault in {"schema", "model_id", "revision", "runtime", "escape"}:
            key, value = {
                "schema": ("schema_version", 2),
                "model_id": ("model_id", "other/model"),
                "revision": ("model_revision", "a" * 40),
                "runtime": ("runtime", "other"),
                "escape": ("required_files", ["../escape"]),
            }[fault]
            manifest[key] = value
            (settings.path / MANIFEST).write_text(json.dumps(manifest))
        elif fault == "missing_file":
            (settings.path / "model.safetensors").unlink()
        elif fault == "empty_file":
            (settings.path / "model.safetensors").write_text("")
        elif fault == "marker":
            (settings.path / IN_PROGRESS).touch()
        elif fault == "symlink":
            (settings.path / "extra").symlink_to(settings.cache_dir)
        elif fault == "remote_code":
            (settings.path / "tokenizer_config.json").write_text(
                '{"auto_map":{"a":"b"}}'
            )
        elif fault == "dimensions":
            (settings.path / "config.json").write_text('{"hidden_size": 512}')
    # Both administrative availability and inference validation reject invalid local artifacts.
    result = ModelArtifactValidator(settings, FakeRuntime()).inspect(
        validate_runtime=validate_runtime
    )
    assert not result.valid and result.error_code == expected
    assert all("secret" not in message for message in result.errors)


def test_valid_artifact_and_no_repeat_download(
    settings: EmbeddingModelSettings,
) -> None:
    manager, runtime, client = make_manager(settings)
    install_fixture(settings)
    assert manager.inspect_sync().valid
    assert manager.ensure_model_available_sync().available
    assert client.calls == runtime.loads == 0
    assert manager.readiness() == "not_loaded"


def test_atomic_download_and_concurrent_load(settings: EmbeddingModelSettings) -> None:
    manager, runtime, client = make_manager(settings)
    with ThreadPoolExecutor(max_workers=6) as executor:
        results = list(executor.map(lambda _: manager.load_sync(), range(6)))
    assert all(info.loaded for info in results)
    assert client.calls == runtime.loads == 1
    assert client.revision == REVISION
    assert runtime.device == "cpu" and runtime.path == settings.path
    assert manager.is_ready() and manager.readiness() == "ready"
    assert not list(settings.path.parent.glob(".model.download-*"))
    assert manager.reload_sync().loaded
    assert runtime.loads == 2 and runtime.unloads == 1
    manager.unload_sync()
    assert not runtime.loaded and not manager.is_loaded()
    assert manager.is_available() and settings.path.exists()


@pytest.mark.parametrize(
    "offline, expected",
    [
        (True, ModelErrorCode.OFFLINE),
        (False, ModelErrorCode.DISABLED),
    ],
)
def test_no_network_modes(
    settings: EmbeddingModelSettings,
    offline: bool,
    expected: ModelErrorCode,
) -> None:
    settings = EmbeddingModelSettings.model_validate(
        {
            **settings.model_dump(),
            "download_enabled": False,
            "local_files_only": offline,
        }
    )
    manager, _, client = make_manager(settings)
    with pytest.raises(ModelError) as error:
        manager.ensure_model_available_sync()
    assert error.value.code == expected
    assert client.calls == 0
    assert manager.get_state() == EmbeddingModelState.NOT_AVAILABLE
    install_fixture(settings)
    assert manager.load_sync().loaded


@pytest.mark.parametrize("invalid", [False, True])
def test_failed_download_preserves_unrelated_and_cleans_staging(
    settings: EmbeddingModelSettings,
    invalid: bool,
) -> None:
    manager, _, client = make_manager(settings)
    unrelated = settings.path.parent / "unrelated"
    unrelated.mkdir()
    (unrelated / "keep").write_text("preserve")
    client.invalid, client.fail = invalid, not invalid
    with pytest.raises(ModelError):
        manager.ensure_model_available_sync()
    assert not settings.path.exists()
    assert (unrelated / "keep").read_text() == "preserve"
    assert not list(settings.path.parent.glob(".model.download-*"))


def test_invalid_existing_artifact_is_never_replaced(
    settings: EmbeddingModelSettings,
) -> None:
    manager, _, client = make_manager(settings)
    settings.path.mkdir()
    (settings.path / "diagnostic").write_text("keep")
    with pytest.raises(ModelError):
        manager.ensure_model_available_sync()
    assert (settings.path / "diagnostic").read_text() == "keep"
    assert client.calls == 0
    assert manager.readiness() == "invalid_artifact"


def test_load_failure_is_sanitized_and_unloaded(
    settings: EmbeddingModelSettings,
) -> None:
    manager, runtime, _ = make_manager(settings)
    install_fixture(settings)
    runtime.fail = True
    with pytest.raises(ModelError) as error:
        manager.load_sync()
    assert error.value.code == ModelErrorCode.UNEXPECTED
    assert "private-token" not in manager.get_model_info().model_dump_json()
    assert runtime.unloads == 1 and not manager.is_loaded()
    assert manager.readiness() == "failed"


def _hold_lock(path: str, ready: Event) -> None:
    with FileLock(path):
        ready.set()
        time.sleep(0.7)


def test_real_process_lock_timeout(settings: EmbeddingModelSettings) -> None:
    manager, _, client = make_manager(settings)
    context = multiprocessing.get_context("spawn")
    ready = context.Event()
    process = context.Process(
        target=_hold_lock, args=(str(manager.downloader.lock_path), ready)
    )
    process.start()
    try:
        assert ready.wait(10)
        with pytest.raises(ModelError) as error:
            manager.ensure_model_available_sync()
        assert error.value.code == ModelErrorCode.LOCK_TIMEOUT
        assert client.calls == 0
    finally:
        process.join(10)
        if process.is_alive():
            process.terminate()
            process.join()
    assert process.exitcode == 0


def _download_worker(values: dict[str, object]) -> None:
    settings = EmbeddingModelSettings.model_validate(values)
    manager, _, _ = make_manager(settings)
    manager.ensure_model_available_sync()


def test_two_processes_recheck_before_promotion(
    settings: EmbeddingModelSettings,
) -> None:
    settings = EmbeddingModelSettings.model_validate(
        {
            **settings.model_dump(),
            "lock_timeout_seconds": 10,
        }
    )
    context = multiprocessing.get_context("spawn")
    processes = [
        context.Process(target=_download_worker, args=(settings.model_dump(),))
        for _ in range(2)
    ]
    for process in processes:
        process.start()
    try:
        for process in processes:
            process.join(20)
            assert process.exitcode == 0
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join()
    assert ModelArtifactValidator(settings, FakeRuntime()).inspect().valid
    assert not list(settings.path.parent.glob(".model.download-*"))


def test_load_unload_do_not_overlap(settings: EmbeddingModelSettings) -> None:
    manager, runtime, _ = make_manager(settings)
    install_fixture(settings)
    with ThreadPoolExecutor(max_workers=2) as executor:
        loading = executor.submit(manager.load_sync)
        deadline = time.monotonic() + 5
        while (
            manager.get_state() != EmbeddingModelState.LOADING
            and time.monotonic() < deadline
        ):
            time.sleep(0.001)
        assert manager.get_state() == EmbeddingModelState.LOADING
        unloading = executor.submit(manager.unload_sync)
        assert loading.result().loaded
        unloading.result()
    assert runtime.loads == runtime.unloads == 1 and not runtime.loaded


def test_snapshot_client_has_bounded_safe_process(
    settings: EmbeddingModelSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = MagicMock()
    monkeypatch.setattr(subprocess, "run", run)
    HuggingFaceSnapshotClient().download(settings, settings.path)
    args, kwargs = run.call_args
    assert REVISION in args[0]
    assert kwargs["timeout"] == settings.download_timeout_seconds
    assert kwargs["stderr"] == subprocess.DEVNULL
    run.side_effect = subprocess.TimeoutExpired("download", 1)
    with pytest.raises(ModelError) as error:
        HuggingFaceSnapshotClient().download(settings, settings.path)
    assert error.value.code == ModelErrorCode.DOWNLOAD_TIMEOUT


@asynccontextmanager
async def existing_lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.existing_started = True
    yield
    app.state.existing_stopped = True


@pytest.mark.parametrize("eager", [False, True])
def test_lifespan_preserves_existing_and_releases_resources(
    settings: EmbeddingModelSettings,
    eager: bool,
) -> None:
    settings = EmbeddingModelSettings.model_validate(
        {
            **settings.model_dump(),
            "load_on_startup": eager,
            "download_on_startup": False,
        }
    )
    manager, runtime, client = make_manager(settings)
    app = FastAPI(lifespan=model_lifespan(existing_lifespan, lambda: manager))
    with TestClient(app):
        assert app.state.existing_started
        assert app.state.embedding_model_manager is manager
        assert runtime.loads == client.calls == int(eager)
    assert app.state.existing_stopped and runtime.unloads == 1


def test_vector_endpoint_without_model_revision_keeps_http_available(
    settings: EmbeddingModelSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A partial semantic configuration must not interrupt core API startup.
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:6333")
    manager, runtime, _ = make_manager(
        settings.model_copy(update={"revision": None, "download_on_startup": False})
    )
    app = FastAPI(lifespan=model_lifespan(existing_lifespan, lambda: manager))
    with TestClient(app) as client:
        assert client.get("/openapi.json").status_code == 200
        assert app.state.semantic_vector_store is None
        assert runtime.loads == 0


def test_eager_startup_failure_is_strict(settings: EmbeddingModelSettings) -> None:
    settings = EmbeddingModelSettings.model_validate(
        {
            **settings.model_dump(),
            "load_on_startup": True,
            "download_enabled": False,
            "local_files_only": True,
        }
    )
    manager, runtime, _ = make_manager(settings)
    app = FastAPI(lifespan=model_lifespan(existing_lifespan, lambda: manager))
    with pytest.raises(ModelError), TestClient(app):
        pass
    assert runtime.unloads == 1


def test_startup_download_does_not_block_or_load_weights(
    settings: EmbeddingModelSettings,
) -> None:
    manager, runtime, client = make_manager(settings)
    entered, release = ThreadEvent(), ThreadEvent()
    download = client.download

    def delayed_download(settings: EmbeddingModelSettings, destination: Path) -> None:
        entered.set()
        assert release.wait(5), "background download was not released"
        download(settings, destination)

    client.download = delayed_download
    app = FastAPI(lifespan=model_lifespan(existing_lifespan, lambda: manager))

    @app.get("/alive")
    def alive() -> dict[str, bool]:
        return {"alive": True}

    with TestClient(app) as api:
        try:
            assert entered.wait(5)
            assert api.get("/alive").json() == {"alive": True}
            assert manager.readiness() == "downloading"
            assert runtime.loads == 0
        finally:
            release.set()
    assert client.calls == 1 and runtime.loads == 0
    assert manager.is_available()
    assert app.state.existing_stopped


def test_background_download_failure_keeps_api_alive(
    settings: EmbeddingModelSettings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    manager, runtime, client = make_manager(settings)
    client.fail = True
    app = FastAPI(lifespan=model_lifespan(existing_lifespan, lambda: manager))
    with TestClient(app):
        deadline = time.monotonic() + 5
        while (
            manager.get_state() != EmbeddingModelState.FAILED
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        assert manager.readiness() == "failed"
        assert manager.get_model_info().last_error_code == ModelErrorCode.DOWNLOAD
        assert runtime.loads == 0
    assert "event=model_startup_download_failed" in caplog.text


@pytest.mark.parametrize("policy", ["disabled", "offline"])
def test_background_startup_respects_download_policy(
    settings: EmbeddingModelSettings,
    policy: str,
) -> None:
    settings = EmbeddingModelSettings.model_validate(
        {
            **settings.model_dump(),
            "download_enabled": False,
            "local_files_only": policy == "offline",
        }
    )
    manager, runtime, client = make_manager(settings)
    app = FastAPI(lifespan=model_lifespan(existing_lifespan, lambda: manager))
    with TestClient(app):
        assert manager.get_state() == EmbeddingModelState.NOT_CHECKED
    assert client.calls == runtime.loads == 0


@pytest.mark.parametrize(
    "command, installed, exit_code",
    [
        ("status", False, 0),
        ("validate", False, 1),
        ("status", True, 0),
        ("validate", True, 0),
        ("ensure", True, 0),
    ],
)
def test_cli_offline_commands(
    settings: EmbeddingModelSettings,
    command: str,
    installed: bool,
    exit_code: int,
    capsys: pytest.CaptureFixture[str],
) -> None:
    manager, runtime, client = make_manager(settings)
    if installed:
        install_fixture(settings)
    assert main([command], manager=manager) == exit_code
    output = capsys.readouterr().out
    assert "private-token" not in output
    assert client.calls == runtime.loads == 0
    json.loads(output)


def test_cli_disabled_ensure(settings: EmbeddingModelSettings) -> None:
    settings = EmbeddingModelSettings.model_validate(
        {
            **settings.model_dump(),
            "download_enabled": False,
        }
    )
    manager, _, client = make_manager(settings)
    assert main(["ensure"], manager=manager) == 1
    assert client.calls == 0


def test_async_operations_offload(settings: EmbeddingModelSettings) -> None:
    manager, _, client = make_manager(settings)

    async def exercise() -> None:
        await asyncio.gather(*(manager.load() for _ in range(4)))
        assert manager.is_ready()
        await manager.reload()
        await manager.unload()

    asyncio.run(exercise())
    assert client.calls == 1 and not manager.is_loaded()


def test_import_has_no_heavy_runtime_side_effects() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import app.semantic_index.model_runtime.manager; "
            "assert 'torch' not in sys.modules; assert 'transformers' not in sys.modules",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_loaded_model_cannot_hide_failed_artifact_recheck(
    settings: EmbeddingModelSettings,
) -> None:
    manager, _, _ = make_manager(settings)
    install_fixture(settings)
    manager.load_sync()
    (settings.path / MANIFEST).write_text("{}")
    assert not manager.inspect_sync().valid
    assert not manager.is_ready()
    with pytest.raises(ModelError):
        manager.load_sync()
    manager.unload_sync()


def test_registry_keeps_deployment_policy(
    settings: EmbeddingModelSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.semantic_index.model import SemanticDistanceMetric, SemanticModelRegistry
    from app.semantic_index.model_runtime import registry

    row = SemanticModelRegistry(
        model_id=settings.model_id,
        model_revision="b" * 40,
        model_path=str(settings.path),
        embedding_dimensions=1024,
        provider="transformers",
        distance_metric=SemanticDistanceMetric.COSINE,
    )
    lookup = MagicMock(return_value=row)
    monkeypatch.setattr(registry, "get_active_model_configuration", lookup)
    resolved = settings_for_active_model(MagicMock(), settings)
    assert resolved.revision == "b" * 40
    assert resolved.device == settings.device
    assert resolved.download_enabled == settings.download_enabled
    assert resolved.path == settings.path
    row.model_path = "/unapproved"
    with pytest.raises(ModelError):
        settings_for_active_model(MagicMock(), settings)
    row.model_path = str(settings.path)
    row.provider = "remote-code"
    with pytest.raises(ModelError):
        settings_for_active_model(MagicMock(), settings)
    row.provider = "transformers"
    row.model_revision = "main"
    with pytest.raises(ModelError):
        settings_for_active_model(MagicMock(), settings)
    lookup.return_value = None
    assert settings_for_active_model(MagicMock(), settings) is settings


def test_cli_native_offline_fixture(
    settings: EmbeddingModelSettings,
) -> None:
    """Exercise the real CLI/config/tokenizer path without real model weights."""
    transformers = pytest.importorskip("transformers")
    tokenizers = pytest.importorskip("tokenizers")
    models = pytest.importorskip("tokenizers.models")

    install_fixture(settings)
    tokenizer = transformers.PreTrainedTokenizerFast(
        tokenizer_object=tokenizers.Tokenizer(
            models.WordLevel({"[UNK]": 0}, unk_token="[UNK]")
        ),
        unk_token="[UNK]",
    )
    tokenizer.save_pretrained(settings.path)
    environment = {
        **os.environ,
        "EMBEDDING_MODEL_PATH": str(settings.path),
        "EMBEDDING_MODEL_CACHE_DIR": str(settings.cache_dir),
        "EMBEDDING_MODEL_REVISION": REVISION,
        "EMBEDDING_MODEL_DOWNLOAD_ENABLED": "false",
        "EMBEDDING_MODEL_LOCAL_FILES_ONLY": "true",
        "HF_HUB_OFFLINE": "1",
    }
    for command in ("status", "validate", "ensure"):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "app.semantic_index.model_runtime.cli",
                command,
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        assert result.returncode == 0, result.stderr
        response = json.loads(result.stdout)
        if command != "ensure":
            assert response["validation"]["valid"]
        assert "private-token" not in result.stdout


def test_real_runtime_enforces_local_safe_load(
    settings: EmbeddingModelSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transformers = pytest.importorskip("transformers")
    config = MagicMock(
        model_type="qwen3", hidden_size=1024, max_position_embeddings=32768
    )
    auto_config, tokenizer, model_factory = MagicMock(), MagicMock(), MagicMock()
    auto_config.from_pretrained.return_value = config
    model_factory.from_pretrained.return_value.config = config
    monkeypatch.setattr(transformers, "AutoConfig", auto_config)
    monkeypatch.setattr(transformers, "AutoTokenizer", tokenizer)
    monkeypatch.setattr(transformers, "AutoModel", model_factory)
    runtime = TransformersRuntime()
    runtime.validate_artifact(settings.path, settings)
    runtime.load(settings.path, settings)
    assert runtime.is_loaded()
    assert model_factory.from_pretrained.call_args.kwargs["use_safetensors"]
    for factory in (auto_config, tokenizer, model_factory):
        for call in factory.from_pretrained.call_args_list:
            assert call.kwargs["local_files_only"] is True
            assert call.kwargs["trust_remote_code"] is False
    runtime.unload()
    assert not runtime.is_loaded()


@pytest.mark.skipif(
    os.environ.get("EMBEDDING_MODEL_REAL_SMOKE") != "1",
    reason="real local Qwen3 model smoke test is opt-in",
)
def test_real_model_smoke() -> None:
    manager = EmbeddingModelManager(embedding_model_settings())
    result = manager.inspect_sync()
    assert result.valid, result.errors
    try:
        assert manager.load_sync().expected_dimensions == 1024
        assert manager.is_ready()
    finally:
        manager.unload_sync()


def test_availability_inspection_never_imports_or_loads_inference_runtime(settings):
    # A configured local model is available even when no Python process has allocated it yet.
    install_fixture(settings)
    runtime = MagicMock()
    validator = ModelArtifactValidator(settings, runtime)
    assert validator.inspect(validate_runtime=False).valid
    runtime.validate_artifact.assert_not_called()
    runtime.load.assert_not_called()
    assert validator.inspect().valid
    runtime.validate_artifact.assert_called_once()
