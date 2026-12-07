import logging
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from filelock import FileLock, Timeout

from .exceptions import ModelError, ModelErrorCode
from .schemas import (
    IN_PROGRESS,
    MANIFEST,
    REQUIRED_FILES,
    ModelManifest,
    ModelValidationResult,
)
from .settings import EmbeddingModelSettings
from .validator import ModelArtifactValidator, checked_path

logger = logging.getLogger(__name__)


class SnapshotClient(Protocol):
    def download(self, settings: EmbeddingModelSettings, destination: Path) -> None: ...


class HuggingFaceSnapshotClient:
    def download(self, settings: EmbeddingModelSettings, destination: Path) -> None:
        """A bounded child process prevents a stalled registry request blocking forever."""
        environment = {
            **os.environ,
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1",
            "HF_HUB_DISABLE_PROGRESS_BARS": "1",
        }
        try:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    __name__,
                    settings.model_id,
                    str(settings.revision),
                    str(destination),
                    str(settings.cache_dir),
                ],
                check=True,
                timeout=settings.download_timeout_seconds,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=environment,
            )
        except subprocess.TimeoutExpired:
            raise ModelError(ModelErrorCode.DOWNLOAD_TIMEOUT) from None
        except (OSError, subprocess.CalledProcessError):
            raise ModelError(ModelErrorCode.DOWNLOAD) from None


class ModelDownloader:
    def __init__(
        self,
        settings: EmbeddingModelSettings,
        validator: ModelArtifactValidator,
        client: SnapshotClient | None = None,
    ) -> None:
        self.settings = settings
        self.validator = validator
        self.client = client if client is not None else HuggingFaceSnapshotClient()

    @property
    def lock_path(self) -> Path:
        return self.settings.path.parent / f".{self.settings.path.name}.download.lock"

    def ensure(self) -> ModelValidationResult:
        """Serialize acquisition across processes, then publish a complete directory."""
        settings = self.settings
        result = self.validator.inspect()
        if result.valid:
            return result
        if result.error_code != ModelErrorCode.MISSING:
            raise ModelError(result.error_code or ModelErrorCode.INVALID)
        if settings.local_files_only:
            raise ModelError(ModelErrorCode.OFFLINE)
        if not settings.download_enabled:
            raise ModelError(ModelErrorCode.DISABLED)
        try:
            checked_path(settings.path.parent).mkdir(
                parents=True, exist_ok=True, mode=0o700
            )
            checked_path(settings.cache_dir).mkdir(
                parents=True, exist_ok=True, mode=0o700
            )
            checked_path(self.lock_path)
            with FileLock(
                self.lock_path, timeout=settings.lock_timeout_seconds, mode=0o600
            ):
                logger.info("event=model_download_lock_acquired")
                # Another worker may have installed the exact revision while we waited.
                result = self.validator.inspect()
                if result.valid:
                    return result
                if result.error_code != ModelErrorCode.MISSING:
                    raise ModelError(result.error_code or ModelErrorCode.INVALID)
                return self._download()
        except Timeout:
            raise ModelError(ModelErrorCode.LOCK_TIMEOUT) from None
        except OSError:
            raise ModelError(ModelErrorCode.FILESYSTEM) from None

    def _download(self) -> ModelValidationResult:
        settings = self.settings
        staging = Path(
            tempfile.mkdtemp(
                prefix=f".{settings.path.name}.download-", dir=settings.path.parent
            )
        )
        try:
            (staging / IN_PROGRESS).touch(mode=0o600)
            logger.info(
                "event=model_download_started model_revision=%s", settings.revision
            )
            self.client.download(settings, staging)
            manifest = ModelManifest(
                model_id=settings.model_id,
                model_revision=settings.revision or "",
                runtime=settings.runtime,
                expected_dimensions=settings.expected_dimensions,
                download_completed_at=datetime.now(UTC),
            )
            (staging / MANIFEST).write_text(manifest.model_dump_json(indent=2))
            (staging / IN_PROGRESS).unlink()
            result = self.validator.inspect(staging)
            if not result.valid:
                raise ModelError(result.error_code or ModelErrorCode.INVALID)
            # Flush the artifact before same-filesystem publication. Invalid existing
            # directories are never removed or overwritten by this manager.
            for item in staging.rglob("*"):
                if item.is_file():
                    with item.open("rb") as stream:
                        os.fsync(stream.fileno())
            checked_path(settings.path)
            if settings.path.exists():
                raise ModelError(ModelErrorCode.INVALID)
            staging.rename(settings.path)
            logger.info(
                "event=model_download_completed model_revision=%s", settings.revision
            )
            return result
        finally:
            # Only this call's mkdtemp directory is eligible; never sweep a shared root.
            if staging.exists() or staging.is_symlink():
                checked_path(staging)
                if (
                    staging.parent != settings.path.parent
                    or not staging.name.startswith(f".{settings.path.name}.download-")
                ):
                    raise ModelError(ModelErrorCode.FILESYSTEM)
                shutil.rmtree(staging)


def _snapshot_main() -> None:
    """Internal child entry point: the parent owns policy, timeout and diagnostics."""
    from huggingface_hub import snapshot_download

    model_id, revision, destination, cache_dir = sys.argv[1:]
    snapshot_download(
        repo_id=model_id,
        revision=revision,
        local_dir=destination,
        cache_dir=cache_dir,
        allow_patterns=list(REQUIRED_FILES),
        token=False,
        endpoint="https://huggingface.co",
        local_files_only=False,
    )


if __name__ == "__main__":
    _snapshot_main()
