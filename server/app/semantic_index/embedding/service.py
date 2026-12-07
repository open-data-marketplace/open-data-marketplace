import asyncio
import hashlib
import json
import logging
from collections.abc import Sequence
from time import monotonic

from anyio import CancelScope, CapacityLimiter, fail_after, to_thread

from .contracts import EmbeddingBackend
from .errors import EmbeddingErrorCode, EmbeddingServiceError
from .schemas import (
    BackendCapabilities,
    BackendEmbedding,
    EmbeddingBatchResult,
    EmbeddingRequestOptions,
    EmbeddingResult,
    EmbeddingServiceInfo,
    ResolvedEmbeddingOptions,
)
from .settings import EmbeddingServiceSettings
from .vectors import validate_vector

logger = logging.getLogger(__name__)


class LocalEmbeddingService:
    """Validate at the application boundary and bound worker-thread inference."""

    def __init__(self, backend: EmbeddingBackend, settings: EmbeddingServiceSettings):
        self.backend = backend
        self.settings = settings
        self._capacity = CapacityLimiter(settings.max_concurrent_requests)
        capabilities = backend.get_capabilities()
        if (
            settings.backend != capabilities.backend_id
            or settings.max_input_tokens > capabilities.max_input_tokens
            or capabilities.dimensions < 1
        ):
            raise EmbeddingServiceError(EmbeddingErrorCode.CONFIGURATION)
        self._identity = capabilities

    def _resolve(
        self, options: EmbeddingRequestOptions | None
    ) -> ResolvedEmbeddingOptions:
        options = EmbeddingRequestOptions() if options is None else options
        if not isinstance(options, EmbeddingRequestOptions):
            raise EmbeddingServiceError(EmbeddingErrorCode.OPTIONS)
        dimensions = (
            self._identity.dimensions
            if options.dimensions is None
            else options.dimensions
        )
        if dimensions != self._identity.dimensions:
            raise EmbeddingServiceError(EmbeddingErrorCode.DIMENSION)
        max_tokens = (
            self.settings.max_input_tokens
            if options.max_tokens is None
            else options.max_tokens
        )
        if (
            not options.normalize
            or not 1 <= max_tokens <= self.settings.max_input_tokens
        ):
            raise EmbeddingServiceError(EmbeddingErrorCode.OPTIONS)
        # Automatically disambiguate vector-affecting configuration and overrides.
        recipe = {
            "algorithm": "local-text-v1",
            "settings": self.settings.model_dump(
                include={
                    "query_instruction",
                    "query_instruction_version",
                    "preprocessing_version",
                }
            ),
            "dimensions": dimensions,
            "max_tokens": max_tokens,
            "truncation": options.truncation,
            "normalization": "l2",
            "text": "lf-surrogates-ufffd",
            "backend_recipe": self._identity.preprocessing_recipe,
            "backend_id": self._identity.backend_id,
        }
        fingerprint = hashlib.sha256(
            json.dumps(recipe, sort_keys=True).encode()
        ).hexdigest()[:16]
        return ResolvedEmbeddingOptions(
            dimensions=dimensions,
            max_tokens=max_tokens,
            truncation=options.truncation,
            preprocessing_version=f"{self.settings.preprocessing_version}:{fingerprint}",
        )

    def _text(self, text: str, index: int) -> str:
        if not isinstance(text, str) or not text.strip():
            raise EmbeddingServiceError(EmbeddingErrorCode.INPUT, input_index=index)
        if len(text) > self.settings.max_input_characters:
            raise EmbeddingServiceError(
                EmbeddingErrorCode.TEXT_TOO_LONG, input_index=index
            )
        # Preserve structured content, case and spacing; replace isolated surrogates.
        return "".join(
            "\ufffd" if 0xD800 <= ord(character) <= 0xDFFF else character
            for character in text.replace("\r\n", "\n").replace("\r", "\n")
        )

    def _check_identity(self, info: BackendCapabilities) -> None:
        expected = self._identity
        if (
            not info.ready
            or info.backend_id != expected.backend_id
            or info.model_id != expected.model_id
            or info.model_revision != expected.model_revision
            or not info.model_revision
            or info.dimensions != expected.dimensions
            or info.preprocessing_recipe != expected.preprocessing_recipe
        ):
            raise EmbeddingServiceError(EmbeddingErrorCode.OUTPUT)

    def _infer(
        self,
        texts: tuple[str, ...],
        query: bool,
        options: ResolvedEmbeddingOptions,
    ) -> EmbeddingBatchResult:
        results: list[EmbeddingResult] = []
        with self.backend.session() as session:
            info = session.capabilities
            self._check_identity(info)
            for start in range(0, len(texts), self.settings.batch_size):
                chunk = texts[start : start + self.settings.batch_size]
                try:
                    output = (
                        (session.encode_query(chunk[0], options),)
                        if query
                        else session.encode_documents(chunk, options)
                    )
                    if len(output) != len(chunk):
                        raise EmbeddingServiceError(EmbeddingErrorCode.OUTPUT)
                    for offset, item in enumerate(output):
                        try:
                            self._validate_item(item, options)
                        except EmbeddingServiceError as error:
                            raise EmbeddingServiceError(
                                error.code, input_index=offset
                            ) from error
                        results.append(
                            EmbeddingResult(
                                **item.model_dump(),
                                dimensions=options.dimensions,
                                normalized=True,
                                model_id=info.model_id,
                                model_revision=info.model_revision or "",
                                backend_id=info.backend_id,
                                preprocessing_version=options.preprocessing_version,
                            )
                        )
                except EmbeddingServiceError as error:
                    index = (
                        None if error.input_index is None else start + error.input_index
                    )
                    raise EmbeddingServiceError(
                        error.code, input_index=index
                    ) from error
            self._check_identity(session.capabilities)
        return EmbeddingBatchResult(
            embeddings=tuple(results),
            count=len(results),
            model_id=info.model_id,
            model_revision=info.model_revision or "",
            backend_id=info.backend_id,
            preprocessing_version=options.preprocessing_version,
        )

    @staticmethod
    def _validate_item(
        item: BackendEmbedding, options: ResolvedEmbeddingOptions
    ) -> None:
        if (
            not isinstance(item, BackendEmbedding)
            or not 1 <= item.token_count <= options.max_tokens
            or (item.truncated and not options.truncation)
        ):
            raise EmbeddingServiceError(EmbeddingErrorCode.OUTPUT)
        validate_vector(item.vector, options.dimensions)

    async def _execute(
        self,
        texts: tuple[str, ...],
        query: bool,
        options: ResolvedEmbeddingOptions,
    ) -> EmbeddingBatchResult:
        started = monotonic()
        try:
            try:
                with fail_after(self.settings.queue_timeout_seconds):
                    await self._capacity.acquire()
            except TimeoutError as error:
                raise EmbeddingServiceError(EmbeddingErrorCode.CAPACITY) from error
            queue_ms = (monotonic() - started) * 1000
            try:
                result = await self._run_inference(texts, query, options)
            finally:
                self._capacity.release()
            logger.info(
                "event=embedding_completed operation=%s backend_id=%s model_id=%s "
                "model_revision=%s batch_size=%s internal_batch_count=%s total_tokens=%s "
                "truncated_item_count=%s dimensions=%s elapsed_ms=%.0f queue_wait_ms=%.0f",
                "query" if query else "documents",
                result.backend_id,
                result.model_id,
                result.model_revision,
                len(texts),
                (len(texts) + self.settings.batch_size - 1) // self.settings.batch_size,
                sum(item.token_count for item in result.embeddings),
                sum(item.truncated for item in result.embeddings),
                options.dimensions,
                (monotonic() - started) * 1000,
                queue_ms,
            )
            return result
        except EmbeddingServiceError as error:
            logger.warning(
                "event=embedding_failed error_code=%s input_index=%s",
                error.code,
                error.input_index,
            )
            raise
        except Exception as error:
            # Third-party runtime boundaries may raise framework-specific failures.
            # Preserve the cause internally but expose only this fixed safe error.
            logger.error(
                "event=embedding_failed error_code=%s", EmbeddingErrorCode.BACKEND
            )
            raise EmbeddingServiceError(EmbeddingErrorCode.BACKEND) from error

    async def _run_inference(
        self,
        texts: tuple[str, ...],
        query: bool,
        options: ResolvedEmbeddingOptions,
    ) -> EmbeddingBatchResult:
        """Drain cancelled asyncio work before releasing its capacity or model lease."""
        worker = asyncio.create_task(
            to_thread.run_sync(self._infer, texts, query, options)
        )
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError as cancelled:
            with CancelScope(shield=True):
                while True:
                    try:
                        await asyncio.shield(worker)
                        break
                    except asyncio.CancelledError:
                        if worker.cancelled():
                            break
                    except Exception:
                        # Cancellation is the caller's outcome, but a worker failure
                        # still needs an explicit safe diagnostic and retrieval.
                        logger.error("event=embedding_cancelled_inference_failed")
                        break
            raise cancelled

    async def embed_documents(
        self,
        texts: Sequence[str],
        *,
        options: EmbeddingRequestOptions | None = None,
    ) -> EmbeddingBatchResult:
        prepared, resolved = self._prepare(texts, options)
        return await self._execute(prepared, False, resolved)

    async def embed_query(
        self,
        text: str,
        *,
        options: EmbeddingRequestOptions | None = None,
    ) -> EmbeddingResult:
        prepared, resolved = self._prepare((text,), options)
        result = await self._execute(prepared, True, resolved)
        return result.embeddings[0]

    def _prepare(
        self,
        texts: Sequence[str],
        options: EmbeddingRequestOptions | None,
    ) -> tuple[tuple[str, ...], ResolvedEmbeddingOptions]:
        try:
            resolved = self._resolve(options)
            if (
                not isinstance(texts, Sequence)
                or isinstance(texts, (str, bytes))
                or not texts
            ):
                raise EmbeddingServiceError(EmbeddingErrorCode.INPUT)
            if len(texts) > self.settings.max_batch_size:
                raise EmbeddingServiceError(EmbeddingErrorCode.BATCH_TOO_LARGE)
            return tuple(
                self._text(text, index) for index, text in enumerate(texts)
            ), resolved
        except EmbeddingServiceError as error:
            logger.warning(
                "event=embedding_validation_failed error_code=%s input_index=%s",
                error.code,
                error.input_index,
            )
            raise

    async def get_info(self) -> EmbeddingServiceInfo:
        info = self.backend.get_capabilities()
        ready = (
            info.ready
            and bool(info.model_revision)
            and info.model_id == self._identity.model_id
            and info.model_revision == self._identity.model_revision
            and info.dimensions == self._identity.dimensions
            and info.backend_id == self._identity.backend_id
            and info.preprocessing_recipe == self._identity.preprocessing_recipe
        )
        return EmbeddingServiceInfo(
            **{
                **info.model_dump(),
                "ready": ready,
                "max_input_tokens": self.settings.max_input_tokens,
            },
            normalize=True,
            max_batch_size=self.settings.max_batch_size,
            preprocessing_version=self._resolve(None).preprocessing_version,
            query_instruction_version=self.settings.query_instruction_version,
        )

    async def is_ready(self) -> bool:
        return (await self.get_info()).ready
