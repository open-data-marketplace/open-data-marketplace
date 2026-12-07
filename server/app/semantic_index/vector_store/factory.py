from typing import Annotated

from fastapi import Depends, Request
from pydantic import ValidationError

from app.semantic_index.embedding.schemas import EmbeddingServiceInfo

from .contracts import SemanticVectorStore
from .errors import VectorErrorCode, VectorStoreError
from .identity import collection_name
from .qdrant import QdrantVectorStore
from .schemas import VectorCollectionSpecification
from .settings import QdrantSettings


def specification_from_embedding(
    info: EmbeddingServiceInfo,
    prefix: str,
) -> VectorCollectionSpecification:
    """Model metadata is authoritative; constructing a vector store never loads weights."""
    if not info.model_revision or not info.normalize:
        raise VectorStoreError(VectorErrorCode.CONFIGURATION)
    try:
        return VectorCollectionSpecification(
            collection_name=collection_name(
                prefix,
                info.model_id,
                info.model_revision,
                info.dimensions,
                info.preprocessing_version,
            ),
            model_id=info.model_id,
            model_revision=info.model_revision,
            dimensions=info.dimensions,
            preprocessing_version=info.preprocessing_version,
        )
    except ValidationError as error:
        raise VectorStoreError(VectorErrorCode.CONFIGURATION) from error


def create_vector_store(
    settings: QdrantSettings,
    info: EmbeddingServiceInfo,
) -> SemanticVectorStore:
    return QdrantVectorStore(
        settings, specification_from_embedding(info, settings.collection_prefix)
    )


def get_vector_store(request: Request) -> SemanticVectorStore:
    store: SemanticVectorStore | None = request.app.state.semantic_vector_store
    if store is None:
        raise VectorStoreError(VectorErrorCode.CONFIGURATION)
    return store


VectorStoreDependency = Annotated[SemanticVectorStore, Depends(get_vector_store)]
