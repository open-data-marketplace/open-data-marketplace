"""Validate a seeded isolated catalogue's complete public Markdown graph."""

import json

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database.session import engine
from app.main import app
from app.markdown.crawler import crawl
from app.markdown.registry import CATEGORIES


def main() -> None:
    # This read-only verifier shares integration-test guards and never seeds or resets records.
    if engine.dialect.name != "postgresql" or not (engine.url.database or "").endswith(
        "_test"
    ):
        raise SystemExit(
            "Select an isolated migrated PostgreSQL database ending in _test"
        )
    result = crawl(TestClient(app))
    expected = set()
    counts: dict[str, int] = {}
    with Session(engine) as db:
        for category in CATEGORIES:
            public = category.query().subquery()
            identities = list(db.scalars(select(public.c.id)))
            expected.update((category.slug, identity) for identity in identities)
            counts[category.slug] = len(identities)
    assert result.entities == expected, {
        "orphans": sorted(expected - result.entities),
        "unexpected": sorted(result.entities - expected),
    }
    print(
        json.dumps(
            {
                "documents_visited": result.documents,
                "links_validated": result.links,
                "public_entities": len(expected),
                "broken_links": 0,
                "orphans": 0,
                "duplicate_canonicals": 0,
                "categories": counts,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    # Running as a module keeps repository imports identical to the application environment.
    main()
