import argparse
import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import datetime

from sqlalchemy.exc import SQLAlchemyError

from app.semantic_index.embedding.contracts import EmbeddingService
from app.semantic_index.embedding.errors import EmbeddingServiceError
from app.semantic_index.model import SemanticEmbeddingType as Kind
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.model_runtime.exceptions import ModelError
from app.semantic_index.representations.builder import ENTITY_MODELS
from app.semantic_index.vector_store.errors import VectorStoreError

from . import admin
from .errors import IndexingCode, IndexingError
from .processor import SemanticIndexJobProcessor
from .providers import VectorStores
from .queue import SemanticIndexEnqueuer, recover
from .settings import WorkerSettings, worker_settings


@asynccontextmanager
async def providers(
    settings: WorkerSettings, fake: bool
) -> AsyncIterator[tuple[EmbeddingService, VectorStores]]:
    from app.core.database import model_registry  # noqa: F401
    from app.core.database.session import SessionLocal, engine
    from app.semantic_index.repository import get_active_model_configuration

    from .resources import offload

    if fake:
        from .fakes import FakeEmbeddingService, FakeVectorStores

        if os.getenv("ENV") not in {"development", "test"} or not (
            engine.url.database or ""
        ).endswith(("_test", "_dev")):
            raise IndexingError(IndexingCode.CONFIGURATION)

        def fake_info() -> tuple[int, str]:
            with SessionLocal() as db:
                model = get_active_model_configuration(db)
                if (
                    model is None
                    or model.provider != "fake"
                    or model.model_id != "test/fake"
                ):
                    raise IndexingError(IndexingCode.MODEL)
                return model.embedding_dimensions, model.model_revision

        dimensions, revision = await offload(fake_info)
        embedding = FakeEmbeddingService(dimensions, revision)
        stores = FakeVectorStores()
        try:
            yield embedding, stores
        finally:
            await stores.close()
        return
    from app.semantic_index.embedding.factory import create_embedding_service
    from app.semantic_index.embedding.settings import embedding_service_settings
    from app.semantic_index.model_runtime.manager import EmbeddingModelManager
    from app.semantic_index.model_runtime.registry import settings_for_active_model
    from app.semantic_index.model_runtime.settings import embedding_model_settings
    from app.semantic_index.vector_store.settings import vector_store_settings

    from .providers import ConfiguredVectorStores

    service_settings = embedding_service_settings()
    if service_settings.backend == "azure_openai":
        # A hosted provider has no local artifact to validate; the health check compares the active model.
        hosted_vector = vector_store_settings()
        if hosted_vector is None:
            raise IndexingError(IndexingCode.CONFIGURATION)
        hosted_stores = ConfiguredVectorStores(hosted_vector)
        try:
            yield (
                create_embedding_service(service_settings, None),
                hosted_stores,
            )
        finally:
            await hosted_stores.close()
        return

    deployment = embedding_model_settings()

    def configured():
        with SessionLocal() as db:
            if get_active_model_configuration(db) is None:
                raise IndexingError(IndexingCode.MODEL)
            return settings_for_active_model(db, deployment)

    manager = EmbeddingModelManager(await offload(configured))
    settings_vector = vector_store_settings()
    if settings_vector is None:
        raise IndexingError(IndexingCode.CONFIGURATION)
    real_stores = ConfiguredVectorStores(settings_vector)
    try:
        # Validate an already provisioned artifact; worker startup never downloads.
        validation = await offload(manager.inspect_sync)
        if not validation.valid:
            raise IndexingError(IndexingCode.CONFIGURATION)
        yield (
            create_embedding_service(embedding_service_settings(), manager),
            real_stores,
        )
    finally:
        try:
            await real_stores.close()
        finally:
            await manager.unload()


async def execute(args: argparse.Namespace, settings: WorkerSettings) -> int:
    from app.core.database import model_registry  # noqa: F401
    from app.core.database.session import SessionLocal, engine
    from app.semantic_index.representations.builder import (
        MarketplaceRepresentationBuilder,
    )

    from .resources import offload
    from .worker import SemanticIndexWorker, health, install_signals

    command = args.command
    try:
        if command in {"worker", "health"}:
            if not settings.indexing_enabled:
                raise IndexingError(IndexingCode.CONFIGURATION)
            async with providers(settings, args.fake) as (embedding, stores):
                await health(SessionLocal, embedding, stores)
                if command == "health":
                    print(json.dumps({"ready": True}))
                    return 0
                processor = SemanticIndexJobProcessor(
                    SessionLocal,
                    engine,
                    settings,
                    embedding,
                    stores,
                    MarketplaceRepresentationBuilder(settings),
                )
                worker = SemanticIndexWorker(settings, SessionLocal, processor)
                restore = install_signals(worker)
                try:
                    # Presence is independent of queue activity, including an idle supervised worker.
                    from app.semantic_index.administration.presence import (
                        worker_presence,
                    )

                    async with worker_presence(SessionLocal, settings.worker_id):
                        await worker.run(once=args.once)
                finally:
                    restore()
                return 0
        enqueuer = SemanticIndexEnqueuer(settings)

        def administrative() -> dict[str, object]:
            if command == "status":
                with SessionLocal() as db:
                    return admin.status(db)
            if command == "recover-abandoned":
                with SessionLocal() as db, db.begin():
                    db.connection(
                        execution_options={"isolation_level": "READ COMMITTED"}
                    )
                    return {"recovered": recover(db, settings)}
            if command == "retry-failed":
                with SessionLocal() as db, db.begin():
                    return {
                        "enqueued": admin.retry_failed(
                            db,
                            enqueuer,
                            limit=args.limit,
                            entity_type=args.entity_type,
                            created_after=args.created_after,
                            model_revision=args.model_revision,
                            dry_run=args.dry_run,
                        ),
                        "dry_run": args.dry_run,
                    }
            kinds = (
                tuple(Kind(value) for value in args.embedding_type)
                if args.embedding_type
                else tuple(Kind)
            )
            if command == "reindex-entity":
                with SessionLocal() as db, db.begin():
                    model = ENTITY_MODELS[args.entity_type]
                    if db.get(model, args.entity_id) is None:
                        raise IndexingError(IndexingCode.REPRESENTATION)
                    return {
                        "job_id": enqueuer.enqueue_manual_reindex(
                            db, args.entity_type, args.entity_id, kinds
                        ).id
                    }
            count = 0
            for entity_type in (
                tuple(Entity) if args.entity_type is None else (args.entity_type,)
            ):
                after = 0
                while True:
                    with SessionLocal() as db, db.begin():
                        if command == "reindex-all":
                            ids = admin.entity_page(
                                db, entity_type, after=after, limit=args.page_size
                            )
                            if not ids:
                                break
                            count += admin.enqueue_page(
                                db,
                                enqueuer,
                                entity_type,
                                ids,
                                kinds,
                                dry_run=args.dry_run,
                            )
                            after = ids[-1]
                        else:
                            rows = admin.stale_page(
                                db,
                                entity_type=entity_type,
                                after=after,
                                limit=args.page_size,
                            )
                            if not rows:
                                break
                            for row in rows:
                                if row.embedding_type in kinds:
                                    if not args.dry_run:
                                        enqueuer.enqueue_manual_reindex(
                                            db,
                                            row.entity_type,
                                            row.entity_id,
                                            (row.embedding_type,),
                                        )
                                    count += 1
                            after = rows[-1].id
            return {"enqueued": count, "dry_run": args.dry_run}

        print(json.dumps(await offload(administrative)))
        return 0
    finally:
        await offload(engine.dispose)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Durable semantic indexing administration"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    descriptions = {
        "worker": "Process durable indexing jobs; providers must already be provisioned.",
        "health": "Check the active model and configured providers without inference.",
        "status": "Report aggregate queue and semantic index record states.",
        "recover-abandoned": "Reschedule expired claims without a live entity lease.",
        "reindex-entity": "Enqueue indexing for one existing Marketplace entity.",
        "reindex-all": "Enqueue existing metadata in bounded pages; no inference.",
        "reindex-stale": "Enqueue representations tracked as stale or failed.",
        "retry-failed": "Create replacement jobs for investigated failures.",
    }
    for command, description in descriptions.items():
        sub = commands.add_parser(command, help=description, description=description)
        if command in {"worker", "health"}:
            sub.add_argument("--fake", action="store_true")
        if command == "worker":
            sub.add_argument("--once", action="store_true")
        if command == "reindex-entity":
            sub.add_argument("entity_type", type=Entity, choices=list(Entity))
            sub.add_argument("entity_id", type=int)
        elif command in {"reindex-all", "reindex-stale", "retry-failed"}:
            sub.add_argument("--entity-type", type=Entity, choices=list(Entity))
            sub.add_argument("--dry-run", action="store_true")
        if command in {"reindex-all", "reindex-stale"}:
            sub.add_argument("--page-size", type=int, default=100)
        if command.startswith("reindex"):
            sub.add_argument("--embedding-type", action="append", choices=list(Kind))
        if command == "retry-failed":
            sub.add_argument("--limit", type=int, default=100)
            sub.add_argument("--created-after", type=datetime.fromisoformat)
            sub.add_argument("--model-revision")
    args = parser.parse_args(argv)
    if (
        not 1 <= getattr(args, "page_size", 100) <= 1000
        or not 1 <= getattr(args, "limit", 100) <= 1000
    ):
        parser.error("page size and limit must be between 1 and 1000")
    if getattr(args, "entity_id", 1) <= 0:
        parser.error("entity ID must be positive")
    logging.basicConfig(level=logging.INFO)
    try:
        return asyncio.run(execute(args, worker_settings()))
    except (
        IndexingError,
        ModelError,
        EmbeddingServiceError,
        VectorStoreError,
    ) as error:
        print(json.dumps({"ready": False, "error_code": error.code}))
        return 1
    except SQLAlchemyError:
        print(json.dumps({"ready": False, "error_code": "semantic_database"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
