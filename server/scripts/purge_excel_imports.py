"""Remove expired temporary Excel payloads without touching glossary content or audit history."""

import argparse

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.core.database.session import SessionLocal, engine
from app.glossaries.excel.repository import purge
from app.glossaries.excel.service import now


def main() -> None:
    # Operators acknowledge the exact environment; schedule this bounded maintenance command hourly.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-name", required=True)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    if not args.confirm or args.database_name != engine.url.database:
        raise SystemExit("A matching --database-name and --confirm are required.")
    removed = 0
    with SessionLocal() as db:
        while True:
            with db.begin():
                count = purge(db, now())
            removed += count
            if count < 500:
                break
    print(f"Purged {removed} expired Excel imports; glossary content was unchanged.")


if __name__ == "__main__":
    main()
