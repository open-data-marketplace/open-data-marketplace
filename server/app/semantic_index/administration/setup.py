"""Explicit preparation leaves catalogue rebuilds and queue submission untouched."""

import asyncio
import logging
from hashlib import sha256
from time import monotonic
from typing import TYPE_CHECKING

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError

from app.audit.service import set_audit_actor
from app.authorization.policy import require_admin
from app.semantic_index import repository
from app.semantic_index.embedding.errors import EmbeddingServiceError
from app.semantic_index.embedding.schemas import EmbeddingServiceInfo
from app.semantic_index.indexing.errors import IndexingCode, IndexingError
from app.semantic_index.indexing.resources import acquire_lease, offload
from app.semantic_index.model import SemanticDistanceMetric
from app.semantic_index.model_runtime.exceptions import ModelError
from app.semantic_index.registration import register_hosted_model, register_model
from app.semantic_index.vector_store.errors import VectorErrorCode, VectorStoreError
from app.semantic_index.vector_store.factory import (
    create_vector_store,
    specification_from_embedding,
)
from app.semantic_index.vector_store.settings import vector_store_settings
from app.users.model import User

from .schemas import (
    SemanticConfiguredModel,
    SemanticPrepareRequest,
    SemanticSetupStatus,
)

if TYPE_CHECKING:
    from .runtime import SemanticServiceController

logger = logging.getLogger(__name__)
START_WAIT_SECONDS = 15


def configured_model(info: EmbeddingServiceInfo) -> SemanticConfiguredModel | None:
    """Fingerprint the deployed vector identity, excluding every connection setting."""
    if not info.model_id.strip() or not info.model_revision or info.dimensions < 1:
        return None
    identity = (
        f"{info.backend_id}:{info.model_id}:{info.model_revision}:{info.dimensions}"
    )
    return SemanticConfiguredModel(
        configuration_id=sha256(identity.encode()).hexdigest(),
        provider=info.backend_id,
        deployment_name=info.model_id,
        model_revision=info.model_revision,
        embedding_dimensions=info.dimensions,
    )


class SemanticSetupService:
    def __init__(self, controller: "SemanticServiceController"):
        self.controller = controller

    async def status(self, actor: User) -> SemanticSetupStatus:
        """A previous prepare survives page reloads without browser-owned readiness flags."""
        require_admin(actor)
        try:
            return await self._status(actor)
        except (SQLAlchemyError, EmbeddingServiceError) as error:
            logger.warning(
                "event=semantic_setup_status_failed actor_id=%s category=%s",
                actor.id,
                type(error).__name__,
            )
            raise HTTPException(
                503,
                "Semantic setup could not be checked. Check database and embedding configuration, then retry.",
            ) from None

    async def _status(self, actor: User) -> SemanticSetupStatus:
        info = await self.controller.embedding.get_info()
        current = await self.controller.status(actor)
        configured = configured_model(info) if current.embedding.live else None

        def registry():
            with self.controller.sessions() as db:
                row = repository.get_active_model_configuration(db)
                if row is None:
                    return None, None, False
                matches = (
                    row.model_id == info.model_id
                    and row.model_revision == info.model_revision
                    and row.embedding_dimensions == info.dimensions
                    and row.distance_metric == SemanticDistanceMetric.COSINE
                    and row.provider
                    == (
                        info.backend_id
                        if info.backend_id == "azure_openai"
                        else self.controller.manager.settings.runtime
                    )
                )
                return row.id, row.model_id, matches

        identifier, name, matches = await offload(registry)
        prepared = configured is not None and matches and current.vector_store_ready
        ready = (
            prepared
            and self.controller.settings.indexing_enabled
            and current.indexing.live
        )
        return SemanticSetupStatus(
            state="READY"
            if ready
            else "STARTING"
            if prepared and current.indexing.state == "starting"
            else "PREPARED"
            if prepared
            else "MODEL_AVAILABLE"
            if configured
            else "NOT_CONFIGURED",
            available_models=[configured] if configured else [],
            active_model_id=identifier,
            active_model_name=name,
            requires_model_switch=identifier is not None and not matches,
            vector_store_ready=current.vector_store_ready,
            worker_ready=ready,
            detail="Indexing service ready."
            if ready
            else current.indexing.detail
            if prepared and not self.controller.settings.indexing_enabled
            else "Model prepared."
            if prepared
            else "Select the configured model and prepare its vector collection."
            if configured
            else "No complete embedding model is available. Check the server embedding configuration and local model files, if applicable.",
        )

    async def prepare(
        self, actor: User, request: SemanticPrepareRequest
    ) -> SemanticSetupStatus:
        """Validate vectors before transactionally activating an approved model."""
        require_admin(actor)
        try:
            return await self._prepare(actor, request)
        except (SQLAlchemyError, EmbeddingServiceError, IndexingError) as error:
            logger.warning(
                "event=semantic_setup_prepare_failed actor_id=%s category=%s",
                actor.id,
                type(error).__name__,
            )
            raise HTTPException(
                422 if isinstance(error, EmbeddingServiceError) else 503,
                "Preparation could not complete. Check database and embedding configuration, then retry.",
            ) from None

    async def _prepare(
        self, actor: User, request: SemanticPrepareRequest
    ) -> SemanticSetupStatus:
        info = await self.controller.embedding.get_info()
        configured = configured_model(info)
        if configured is None:
            raise HTTPException(
                422, "The configured embedding model metadata is incomplete."
            )
        if request.configuration_id != configured.configuration_id:
            raise HTTPException(
                400, "The selected model configuration has changed. Reopen this dialog."
            )

        def reserve():
            # A database-scoped lease fences even the first registration across API processes.
            with self.controller.sessions() as db:
                return acquire_lease(db.get_bind().engine, "model_setup", 0)

        try:
            lease = await offload(reserve)
        except IndexingError as error:
            raise HTTPException(
                409 if error.code == IndexingCode.BUSY else 503,
                "Model preparation is already in progress. Refresh status and retry.",
            ) from None
        try:
            current = await self.status(actor)
            if not current.available_models:
                raise HTTPException(422, current.detail)
            if current.requires_model_switch:
                if not request.confirm_model_switch:
                    raise HTTPException(
                        409,
                        "Another model is active. Confirm the model switch before preparing.",
                    )
                health = await self.controller.status(actor)
                if health.indexing.live or health.indexing.state == "starting":
                    raise HTTPException(
                        409,
                        "Stop existing indexing workers before switching the active model.",
                    )
            settings = vector_store_settings()
            if settings is None:
                raise HTTPException(
                    422, "Configure Qdrant before preparing semantic indexing."
                )
            specification = specification_from_embedding(
                info, settings.collection_prefix
            )
            store = create_vector_store(
                settings.model_copy(update={"create_collections": True}), info
            )
            try:
                await store.ensure_collection(specification)
            finally:
                await store.close()

            def register():
                with self.controller.sessions() as db, db.begin():
                    set_audit_actor(db, actor)
                    lease.require_owner()
                    if info.backend_id == "azure_openai":
                        return register_hosted_model(db, info)
                    return register_model(db, self.controller.manager.settings)

            identifier = await offload(register)
            logger.info(
                "event=semantic_setup_prepared actor_id=%s model_registry_id=%s",
                actor.id,
                identifier,
            )
        except VectorStoreError as error:
            conflict = error.code in {
                VectorErrorCode.INCOMPATIBLE,
                VectorErrorCode.DIMENSION,
            }
            logger.warning(
                "event=semantic_setup_prepare_failed actor_id=%s error_code=%s",
                actor.id,
                error.code,
            )
            raise HTTPException(
                409 if conflict else 503,
                "The existing Qdrant collection has incompatible dimensions or metadata. Resolve its configuration without deleting existing vectors."
                if conflict
                else str(error),
            ) from None
        except ModelError:
            logger.warning(
                "event=semantic_setup_registry_conflict actor_id=%s", actor.id
            )
            raise HTTPException(
                409,
                "The registered model metadata differs from this deployment. Resolve the registry configuration before retrying.",
            ) from None
        except SQLAlchemyError as error:
            logger.warning(
                "event=semantic_setup_database_failed actor_id=%s category=%s",
                actor.id,
                type(error).__name__,
            )
            raise HTTPException(
                503,
                "Model registration could not be saved. No active-model change was committed; retry preparation.",
            ) from None
        finally:
            await offload(lease.close)
        return await self.status(actor)

    async def start(self, actor: User) -> SemanticSetupStatus:
        """Use the existing supervisor and require observed health, not an accepted command."""
        require_admin(actor)
        current = await self.status(actor)
        if current.state == "READY":
            return current
        if current.state not in {"PREPARED", "STARTING"}:
            raise HTTPException(
                409,
                "Prepare the configured model and vector store before starting indexing.",
            )
        await self.controller.start_indexing(actor)
        deadline = monotonic() + START_WAIT_SECONDS
        while True:
            current = await self.status(actor)
            if current.worker_ready:
                logger.info("event=semantic_setup_ready actor_id=%s", actor.id)
                return current
            if monotonic() >= deadline:
                logger.warning(
                    "event=semantic_setup_worker_pending actor_id=%s", actor.id
                )
                raise HTTPException(
                    503,
                    "The worker is not ready yet. Check service status and retry; an existing startup will not be duplicated.",
                )
            await asyncio.sleep(0.5)
