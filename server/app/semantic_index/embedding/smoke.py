"""Explicit local-only catastrophic-configuration diagnostic, not a quality benchmark."""

import argparse
import asyncio
import math

from app.semantic_index.model_runtime.manager import EmbeddingModelManager
from app.semantic_index.model_runtime.settings import embedding_model_settings

from .factory import create_embedding_service
from .settings import embedding_service_settings


async def run() -> None:
    config = embedding_model_settings().model_copy(
        update={"download_enabled": False, "local_files_only": True}
    )
    manager = EmbeddingModelManager(config)
    if not manager.inspect_sync().valid:
        raise RuntimeError("Smoke diagnostic requires a validated local model.")
    service = create_embedding_service(embedding_service_settings(), manager)
    cases = (
        (
            "Find data for predicting insurance customer churn",
            "Customer interaction and policy renewal history for retention analysis.",
            "Office building maintenance schedules and room reservations.",
        ),
        (
            "klantverloop voorspellen",
            "customer churn and retention analysis",
            "datacenter capacity monitoring",
        ),
    )
    try:
        for index, (query, relevant, unrelated) in enumerate(cases):
            document_vectors = await service.embed_documents((relevant, unrelated))
            query_vector = await service.embed_query(query)
            scores = [
                math.fsum(
                    a * b for a, b in zip(query_vector.vector, row.vector, strict=True)
                )
                for row in document_vectors.embeddings
            ]
            print(
                f"smoke_case={index + 1} relevant={scores[0]:.6f} unrelated={scores[1]:.6f}"
            )
            if scores[0] <= scores[1]:
                raise RuntimeError(
                    "Semantic smoke diagnostic failed; inspect the vector recipe."
                )
    finally:
        await manager.unload()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run",
        action="store_true",
        required=True,
        help="Explicitly load the local model",
    )
    parser.parse_args()
    asyncio.run(run())


if __name__ == "__main__":
    main()
