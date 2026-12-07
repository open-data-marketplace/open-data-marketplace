import argparse
import asyncio
import json
from collections.abc import Sequence

from app.semantic_index.embedding.errors import EmbeddingServiceError
from app.semantic_index.embedding.factory import create_embedding_service
from app.semantic_index.embedding.settings import embedding_service_settings
from app.semantic_index.model_runtime.exceptions import ModelError
from app.semantic_index.model_runtime.manager import EmbeddingModelManager
from app.semantic_index.model_runtime.settings import embedding_model_settings

from .errors import VectorErrorCode, VectorStoreError
from .factory import create_vector_store, specification_from_embedding
from .settings import vector_store_settings


async def execute(command: str) -> int:
    """Administrative commands use configured metadata, never inference or downloads."""
    manager = EmbeddingModelManager(embedding_model_settings())
    service = create_embedding_service(embedding_service_settings(), manager)
    settings = vector_store_settings()
    if settings is None:
        raise VectorStoreError(VectorErrorCode.CONFIGURATION)
    info = await service.get_info()
    store = create_vector_store(settings, info)
    spec = specification_from_embedding(info, settings.collection_prefix)
    try:
        if command == "status":
            status = await store.get_info()
            print(status.model_dump_json())
            return 0 if status.ready else 1
        if command == "ensure-collection":
            print((await store.ensure_collection(spec)).model_dump_json())
            return 0
        validation = await store.validate_collection(spec)
        print(validation.model_dump_json())
        return 0 if validation.valid else 1
    finally:
        await store.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Semantic vector collection administration"
    )
    parser.add_argument(
        "command", choices=("status", "ensure-collection", "validate-collection")
    )
    try:
        return asyncio.run(execute(parser.parse_args(argv).command))
    except (VectorStoreError, ModelError, EmbeddingServiceError) as error:
        print(json.dumps({"error_code": error.code, "error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
