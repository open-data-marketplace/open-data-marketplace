import argparse
import json
from collections.abc import Sequence

from .exceptions import ModelError, ModelErrorCode
from .manager import EmbeddingModelManager
from .settings import embedding_model_settings


def main(
    argv: Sequence[str] | None = None,
    *,
    manager: EmbeddingModelManager | None = None,
) -> int:
    """Operator-only lifecycle entry point; status and validate are always offline."""
    parser = argparse.ArgumentParser(description="Local embedding model lifecycle")
    parser.add_argument(
        "command", choices=("status", "validate", "ensure", "load-smoke-test")
    )
    command = parser.parse_args(argv).command
    try:
        manager = (
            manager
            if manager is not None
            else EmbeddingModelManager(embedding_model_settings())
        )
        if command in {"status", "validate"}:
            result = manager.inspect_sync()
            print(
                json.dumps(
                    {
                        "model": manager.get_model_info().model_dump(mode="json"),
                        "validation": result.model_dump(mode="json"),
                        "readiness": manager.readiness(),
                    }
                )
            )
            return 0 if command == "status" or result.valid else 1
        if command == "ensure":
            manager.ensure_model_available_sync()
        else:
            # Smoke testing must never acquire a missing model implicitly.
            result = manager.inspect_sync()
            if not result.valid:
                raise ModelError(result.error_code or ModelErrorCode.INVALID)
            try:
                manager.load_sync()
            finally:
                manager.unload_sync()
        print(manager.get_model_info().model_dump_json())
        return 0
    except ModelError as error:
        print(json.dumps({"error_code": error.code, "error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
