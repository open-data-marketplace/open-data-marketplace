"""Score submitted Data Product revisions outside the request process."""

from app.core.database import model_registry  # noqa: F401
from app.data_products.review import process_next_review
from scripts.sync_worker import run_loop


def main() -> None:
    # Use the common poll loop and stop between committed dimension results.
    run_loop(
        "product-review",
        lambda _settings, stopped: not stopped() and process_next_review(),
    )


if __name__ == "__main__":
    main()
