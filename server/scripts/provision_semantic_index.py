"""Explicitly provision the configured semantic model, collection and registry."""

import asyncio
import json

from sqlalchemy.exc import SQLAlchemyError

from app.semantic_index.embedding.errors import EmbeddingServiceError
from app.semantic_index.embedding.factory import create_embedding_service
from app.semantic_index.embedding.settings import (
    EmbeddingServiceSettings,
    embedding_service_settings,
)
from app.semantic_index.indexing.resources import offload
from app.semantic_index.model_runtime.exceptions import ModelError, ModelErrorCode
from app.semantic_index.model_runtime.manager import EmbeddingModelManager
from app.semantic_index.model_runtime.settings import embedding_model_settings
from app.semantic_index.registration import register_hosted_model, register_model
from app.semantic_index.vector_store.errors import VectorErrorCode, VectorStoreError
from app.semantic_index.vector_store.factory import (
    create_vector_store,
    specification_from_embedding,
)
from app.semantic_index.vector_store.settings import vector_store_settings


async def provision_hosted(
    service_settings: EmbeddingServiceSettings,
) -> dict[str, object]:
    """Prepare the vector collection and register a hosted embedding deployment."""
    from app.core.database import model_registry  # noqa: F401
    from app.core.database.session import SessionLocal, engine

    vector = vector_store_settings()
    if vector is None:
        raise VectorStoreError(VectorErrorCode.CONFIGURATION)
    try:
        info = await create_embedding_service(service_settings, None).get_info()
        specification = specification_from_embedding(info, vector.collection_prefix)
        store = create_vector_store(
            vector.model_copy(update={"create_collections": True}), info
        )
        try:
            await store.ensure_collection(specification)
        finally:
            await store.close()

        def register() -> int:
            with SessionLocal() as db, db.begin():
                return register_hosted_model(db, info)

        identifier = await offload(register)
        return {
            "model_registry_id": identifier,
            "collection": specification.collection_name,
        }
    finally:
        await offload(engine.dispose)


async def provision() -> dict[str, object]:
    """Prepare external resources before selecting the model for new indexing work."""
    from app.core.database import model_registry  # noqa: F401
    from app.core.database.session import SessionLocal, engine

    service_settings = embedding_service_settings()
    if service_settings.backend == "azure_openai":
        return await provision_hosted(service_settings)
    settings = embedding_model_settings()
    vector = vector_store_settings()
    if settings.revision is None:
        raise ModelError(ModelErrorCode.CONFIGURATION)
    if vector is None:
        raise VectorStoreError(VectorErrorCode.CONFIGURATION)
    manager = EmbeddingModelManager(settings)
    try:
        # Acquisition follows the deployment's explicit download and offline policy.
        await offload(manager.ensure_model_available_sync)
        embedding = create_embedding_service(embedding_service_settings(), manager)
        info = await embedding.get_info()
        specification = specification_from_embedding(info, vector.collection_prefix)
        # Collection creation is permitted for this explicit provisioning command only.
        store = create_vector_store(
            vector.model_copy(update={"create_collections": True}), info
        )
        try:
            await store.ensure_collection(specification)
        finally:
            await store.close()

        def register() -> int:
            # The active selection changes atomically after prerequisites succeed.
            with SessionLocal() as db, db.begin():
                return register_model(db, settings)

        identifier = await offload(register)
        return {
            "model_registry_id": identifier,
            "collection": specification.collection_name,
        }
    finally:
        await manager.unload()
        await offload(engine.dispose)


def main() -> int:
    """Report safe provisioning diagnostics without exposing connection credentials."""
    try:
        print(json.dumps(asyncio.run(provision())))
        return 0
    except (ModelError, EmbeddingServiceError, VectorStoreError) as error:
        print(json.dumps({"ready": False, "error_code": error.code}))
        return 1
    except SQLAlchemyError:
        print(json.dumps({"ready": False, "error_code": "semantic_database"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
