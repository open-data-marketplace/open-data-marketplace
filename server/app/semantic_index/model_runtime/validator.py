import json
import logging
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from .exceptions import MESSAGES, ModelError, ModelErrorCode
from .runtime import EmbeddingModelRuntime
from .schemas import (
    IN_PROGRESS,
    MANIFEST,
    REQUIRED_FILES,
    ModelManifest,
    ModelValidationResult,
)
from .settings import EmbeddingModelSettings

logger = logging.getLogger(__name__)


def checked_path(path: Path) -> Path:
    """Reject symlink components rather than allowing an artifact to escape its mount."""
    if ".." in path.parts or any(part.is_symlink() for part in (path, *path.parents)):
        raise ModelError(ModelErrorCode.INVALID)
    return path


class ModelArtifactValidator:
    def __init__(
        self, settings: EmbeddingModelSettings, runtime: EmbeddingModelRuntime
    ):
        self.settings = settings
        self.runtime = runtime

    def inspect(
        self, path: Path | None = None, *, validate_runtime: bool = True
    ) -> ModelValidationResult:
        """Offline inspection returns safe structured failure details, never raw errors."""
        missing: tuple[str, ...] = ()
        try:
            target = checked_path(path or self.settings.path)
            if not target.exists():
                raise ModelError(ModelErrorCode.MISSING)
            if not target.is_dir() or (target / IN_PROGRESS).exists():
                raise ModelError(ModelErrorCode.INVALID)
            # Reject all symlinks, including optional files the runtime might discover.
            if any(item.is_symlink() for item in target.rglob("*")):
                raise ModelError(ModelErrorCode.INVALID)
            manifest = ModelManifest.model_validate_json(
                (target / MANIFEST).read_bytes()
            )
            if (
                manifest.model_id != self.settings.model_id
                or manifest.model_revision != self.settings.revision
                or manifest.runtime != self.settings.runtime
                or manifest.expected_dimensions != self.settings.expected_dimensions
            ):
                raise ModelError(ModelErrorCode.MISMATCH)
            missing = tuple(
                name
                for name in REQUIRED_FILES
                if not (target / name).is_file() or (target / name).stat().st_size == 0
            )
            if missing:
                raise ModelError(ModelErrorCode.INVALID)
            # Remote-code metadata is disallowed even though loading also disables it.
            for name in ("config.json", "tokenizer_config.json"):
                metadata = json.loads((target / name).read_bytes())
                if not isinstance(metadata, dict) or metadata.get("auto_map"):
                    raise ModelError(ModelErrorCode.INVALID)
                if name == "config.json" and (
                    metadata.get("model_type") != "qwen3"
                    or metadata.get("hidden_size") != self.settings.expected_dimensions
                ):
                    raise ModelError(ModelErrorCode.MISMATCH)
            # Settings can check downloaded files without importing inference dependencies or loading weights.
            if validate_runtime:
                self.runtime.validate_artifact(target, self.settings)
            logger.info("event=model_validation_completed result=valid")
            return ModelValidationResult(
                valid=True, manifest=manifest, validated_at=datetime.now(UTC)
            )
        except (OSError, ValueError, ValidationError) as error:
            code = (
                ModelErrorCode.FILESYSTEM
                if isinstance(error, PermissionError)
                else ModelErrorCode.INVALID
            )
        except ModelError as error:
            code = error.code
        logger.warning(
            "event=model_validation_completed result=invalid error_code=%s", code
        )
        return ModelValidationResult(
            valid=False,
            missing_files=missing,
            error_code=code,
            errors=(MESSAGES[code],),
        )
