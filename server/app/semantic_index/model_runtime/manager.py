import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from threading import Lock, RLock
from time import monotonic
from typing import TypeVar

from anyio import to_thread

from .downloader import ModelDownloader
from .exceptions import ModelError, ModelErrorCode
from .runtime import EmbeddingModelRuntime, TransformersRuntime
from .schemas import EmbeddingModelInfo, EmbeddingModelState, ModelValidationResult
from .settings import EmbeddingModelSettings
from .validator import ModelArtifactValidator

logger = logging.getLogger(__name__)
T = TypeVar("T")
State = EmbeddingModelState


class EmbeddingModelManager:
    """Serialize lifecycle operations off the event loop; snapshots remain nonblocking."""

    def __init__(
        self,
        settings: EmbeddingModelSettings,
        runtime: EmbeddingModelRuntime | None = None,
        downloader: ModelDownloader | None = None,
    ) -> None:
        self.settings = settings
        self.runtime = runtime if runtime is not None else TransformersRuntime()
        self.validator = ModelArtifactValidator(settings, self.runtime)
        self.downloader = (
            downloader
            if downloader is not None
            else ModelDownloader(settings, self.validator)
        )
        self._operation_lock = Lock()
        self._info_lock = RLock()
        self._info = EmbeddingModelInfo(
            model_id=settings.model_id,
            model_revision=settings.revision,
            model_path=str(settings.path),
            runtime=settings.runtime,
            runtime_version=None,
            device=settings.device,
            expected_dimensions=settings.expected_dimensions,
        )

    def _update(self, **changes: object) -> None:
        with self._info_lock:
            self._info = EmbeddingModelInfo.model_validate(
                {
                    **self._info.model_dump(),
                    **changes,
                }
            )
        logger.info("event=model_state_changed state=%s", self._info.state)

    def _run(self, operation: str, callback: Callable[[], T]) -> T:
        started = monotonic()
        with self._operation_lock:
            try:
                return callback()
            except ModelError as error:
                self._record_error(error)
                raise
            except Exception:
                # The lifecycle boundary deliberately discards raw third-party errors.
                error = ModelError(ModelErrorCode.UNEXPECTED)
                self._record_error(error)
                raise error from None
            finally:
                logger.info(
                    "event=model_operation_completed operation=%s model_id=%s "
                    "model_revision=%s runtime=%s device=%s elapsed_ms=%.0f",
                    operation,
                    self.settings.model_id,
                    self.settings.revision,
                    self.settings.runtime,
                    self.settings.device,
                    (monotonic() - started) * 1000,
                )

    def _record_error(self, error: ModelError) -> None:
        unavailable = error.code in {
            ModelErrorCode.MISSING,
            ModelErrorCode.DISABLED,
            ModelErrorCode.OFFLINE,
        }
        self._update(
            state=State.NOT_AVAILABLE if unavailable else State.FAILED,
            last_error_code=error.code,
            last_error_message=str(error),
        )
        logger.error("event=model_lifecycle_failed error_code=%s", error.code)

    def get_model_info(self) -> EmbeddingModelInfo:
        with self._info_lock:
            return self._info

    def get_state(self) -> State:
        return self.get_model_info().state

    def is_available(self) -> bool:
        return self.get_model_info().available

    def is_loaded(self) -> bool:
        return self.get_model_info().loaded

    def is_ready(self) -> bool:
        info = self.get_model_info()
        return info.available and info.loaded and info.state == State.LOADED

    def readiness(self) -> str:
        """Internal readiness deliberately omits filesystem paths and raw exceptions."""
        info = self.get_model_info()
        if self.is_ready():
            return "ready"
        if info.state in {
            State.DOWNLOADING,
            State.LOADING,
            State.UNLOADING,
            State.CHECKING,
        }:
            return info.state.value
        if info.last_error_code in {
            ModelErrorCode.INVALID,
            ModelErrorCode.MISMATCH,
        }:
            return "invalid_artifact"
        if info.last_error_code in {
            ModelErrorCode.MISSING,
            ModelErrorCode.DISABLED,
            ModelErrorCode.OFFLINE,
        }:
            return str(info.last_error_code)
        return "failed" if info.state == State.FAILED else "not_loaded"

    def _inspect(self) -> ModelValidationResult:
        self._update(state=State.CHECKING)
        result = self.validator.inspect()
        self._update(
            available=result.valid,
            manifest_schema_version=result.manifest.schema_version
            if result.manifest
            else None,
            validated_at=result.validated_at,
        )
        if result.valid:
            self._update(
                state=State.LOADED if self.is_loaded() else State.AVAILABLE,
                last_error_code=None,
                last_error_message=None,
            )
        else:
            self._record_error(ModelError(result.error_code or ModelErrorCode.INVALID))
        return result

    def inspect_sync(self) -> ModelValidationResult:
        return self._run("inspect", self._inspect)

    def _ensure(self) -> EmbeddingModelInfo:
        result = self._inspect()
        if not result.valid:
            if result.error_code != ModelErrorCode.MISSING:
                raise ModelError(result.error_code or ModelErrorCode.INVALID)
            self._update(state=State.DOWNLOADING)
            result = self.downloader.ensure()
            self._update(
                available=True,
                state=State.AVAILABLE,
                last_error_code=None,
                last_error_message=None,
                validated_at=result.validated_at,
                manifest_schema_version=result.manifest.schema_version
                if result.manifest
                else None,
            )
        return self.get_model_info()

    def ensure_model_available_sync(self) -> EmbeddingModelInfo:
        return self._run("ensure", self._ensure)

    def _load(self) -> EmbeddingModelInfo:
        if self.is_loaded():
            if self.is_ready():
                return self.get_model_info()
            # A failed artifact recheck cannot be turned into success by a cache hit.
            raise ModelError(
                self.get_model_info().last_error_code or ModelErrorCode.LOAD
            )
        self._ensure()
        self._update(state=State.LOADING)
        try:
            self.runtime.load(self.settings.path, self.settings)
            if not self.runtime.is_loaded():
                raise ModelError(ModelErrorCode.LOAD)
        except Exception:
            # A failed load must not retain a partially allocated runtime.
            self.runtime.unload()
            raise
        self._update(
            state=State.LOADED,
            loaded=True,
            loaded_at=datetime.now(UTC),
            runtime_version=self.runtime.runtime_version(),
        )
        return self.get_model_info()

    def load_sync(self) -> EmbeddingModelInfo:
        return self._run("load", self._load)

    @contextmanager
    def inference_session(
        self,
    ) -> Iterator[tuple[EmbeddingModelInfo, EmbeddingModelRuntime]]:
        """Lease one loaded revision for an entire request, excluding unload/reload.

        The existing lifecycle mutex deliberately serializes inference as well.
        Call only from a worker thread; never hold the filesystem download lock.
        """
        with self._operation_lock:
            try:
                info = self._load()
            except ModelError as error:
                self._record_error(error)
                raise
            except Exception as cause:
                error = ModelError(ModelErrorCode.UNEXPECTED)
                self._record_error(error)
                raise error from cause
            yield info, self.runtime

    def _unload(self) -> None:
        self._update(state=State.UNLOADING)
        self.runtime.unload()
        self._update(
            loaded=False,
            loaded_at=None,
            state=State.AVAILABLE if self.is_available() else State.NOT_CHECKED,
            last_error_code=None,
            last_error_message=None,
        )

    def unload_sync(self) -> None:
        self._run("unload", self._unload)

    def reload_sync(self) -> EmbeddingModelInfo:
        def reload_model() -> EmbeddingModelInfo:
            self._unload()
            return self._load()

        return self._run("reload", reload_model)

    async def ensure_model_available(self) -> EmbeddingModelInfo:
        return await to_thread.run_sync(self.ensure_model_available_sync)

    async def load(self) -> EmbeddingModelInfo:
        return await to_thread.run_sync(self.load_sync)

    async def unload(self) -> None:
        await to_thread.run_sync(self.unload_sync)

    async def reload(self) -> EmbeddingModelInfo:
        return await to_thread.run_sync(self.reload_sync)
