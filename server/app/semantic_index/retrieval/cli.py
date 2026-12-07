import argparse
import asyncio
import json

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.semantic_index.embedding.errors import EmbeddingServiceError
from app.semantic_index.model_runtime.exceptions import ModelError
from app.semantic_index.vector_store.errors import VectorStoreError

from .errors import Code, RetrievalError
from .schemas import Mode, RetrievalRequest
from .settings import retrieval_settings


async def execute(args: argparse.Namespace) -> int:
    settings = retrieval_settings()
    if args.synthetic:
        from .evaluation import load_dataset, service_for_dataset
        from .schemas import RetrievalContext

        dataset = load_dataset()
        service = await service_for_dataset(dataset, settings)
        if args.command == "status":
            info = await service.get_info()
            print(info.model_dump_json())
            return 0 if info.ready else 1
        response = await service.search(
            RetrievalRequest(query=args.query, search_mode=args.mode),
            RetrievalContext(principal_id=1, is_administrator=True),
        )
        print(response.model_dump_json())
        return 0
    from app.authorization import policy
    from app.core.database import model_registry  # noqa: F401
    from app.core.database.session import SessionLocal, engine
    from app.semantic_index.indexing.cli import providers
    from app.semantic_index.indexing.resources import offload
    from app.semantic_index.indexing.settings import WorkerSettings
    from app.users.model import User

    from .factory import context_for_user
    from .repository import MarketplaceRepository
    from .service import HybridRetrievalService

    try:
        context = None
        if args.command == "search":

            def authorize():
                with SessionLocal() as db:
                    user = db.get(User, args.principal_id)
                    if user is None or not policy.is_admin(user):
                        raise RetrievalError(Code.AUTHORIZATION)
                    return context_for_user(user, settings)

            context = await offload(authorize)
        async with providers(WorkerSettings(), False) as (embedding, stores):
            from app.semantic_index.indexing.providers import active_spec

            service = HybridRetrievalService(
                settings,
                MarketplaceRepository(SessionLocal, settings),
                embedding,
                stores.get(active_spec(await embedding.get_info(), stores)),
            )
            if args.command == "status":
                info = await service.get_info()
                print(info.model_dump_json())
                return 0 if info.ready else 1
            if context is None:
                raise RetrievalError(Code.AUTHORIZATION)
            response = await service.search(
                RetrievalRequest(query=args.query, search_mode=args.mode), context
            )
            print(response.model_dump_json())
            return 0
    finally:
        await offload(engine.dispose)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Sanitized retrieval diagnostics; real search requires an explicit administrator"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "search"):
        command = sub.add_parser(name)
        command.add_argument("--synthetic", action="store_true")
        if name == "search":
            command.add_argument("--principal-id", type=int)
            command.add_argument("--query", required=True)
            command.add_argument("--mode", type=Mode, choices=list(Mode), default=None)
    args = parser.parse_args()
    if args.command == "search" and not args.synthetic and args.principal_id is None:
        parser.error("real search requires --principal-id of an existing administrator")
    try:
        return asyncio.run(execute(args))
    except ValidationError:
        print(json.dumps({"ready": False, "error_code": Code.INPUT.value}))
        return 1
    except (
        RetrievalError,
        ModelError,
        EmbeddingServiceError,
        VectorStoreError,
    ) as error:
        print(json.dumps({"ready": False, "error_code": error.code}))
        return 1
    except SQLAlchemyError:
        print(json.dumps({"ready": False, "error_code": "retrieval_database"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
