"""Process durable AI mapping analyses with bounded provider concurrency."""

from app.core.database import model_registry  # noqa: F401
from app.glossaries.ai_mapping.jobs import process_next_mapping
from scripts.sync_worker import run_loop


def main() -> None:
    # Reuse established polling, shutdown and sanitized worker error conventions.
    run_loop(
        "ai-mapping",
        lambda _settings, stopped: process_next_mapping(should_stop=stopped),
    )


if __name__ == "__main__":
    main()
