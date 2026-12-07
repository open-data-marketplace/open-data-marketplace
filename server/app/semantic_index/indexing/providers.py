from typing import Protocol

from app.semantic_index.embedding.schemas import EmbeddingServiceInfo
from app.semantic_index.vector_store.contracts import SemanticVectorStore
from app.semantic_index.vector_store.factory import specification_from_embedding
from app.semantic_index.vector_store.qdrant import QdrantVectorStore
from app.semantic_index.vector_store.schemas import VectorCollectionSpecification
from app.semantic_index.vector_store.settings import QdrantSettings


class VectorStores(Protocol):
    prefix: str
    backend_id: str

    def get(
        self, specification: VectorCollectionSpecification
    ) -> SemanticVectorStore: ...
    async def close(self) -> None: ...


class ConfiguredVectorStores:
    """Reuse the existing adapter; cache one client per exact historical vector scope."""

    backend_id = "qdrant"

    def __init__(self, settings: QdrantSettings):
        self.settings = settings
        self.prefix = settings.collection_prefix
        self.stores: dict[str, SemanticVectorStore] = {}

    def get(self, specification: VectorCollectionSpecification) -> SemanticVectorStore:
        key = specification.collection_name
        if key not in self.stores:
            self.stores[key] = QdrantVectorStore(self.settings, specification)
        return self.stores[key]

    async def close(self) -> None:
        for store in self.stores.values():
            await store.close()
        self.stores.clear()


def active_spec(
    info: EmbeddingServiceInfo, stores: VectorStores
) -> VectorCollectionSpecification:
    return specification_from_embedding(info, stores.prefix)
