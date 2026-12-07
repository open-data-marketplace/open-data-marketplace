"""Discovery filtering against an isolated PostgreSQL database; all inserts roll back."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core.database.session import SessionLocal, engine
from app.domains.model import Domain
from app.use_cases.model import UseCase
from app.use_cases.service import list_use_cases
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


def test_discovery_combines_filters_search_sort_and_pagination() -> None:
    prefix = f"discovery-{uuid4().hex[:12]}"
    with SessionLocal() as db:
        try:
            owner = User(
                username=f"{prefix}-owner",
                firstname="Discovery",
                lastname="Owner",
                password="unused-test-hash",
                email=f"{prefix}@example.com",
                role="guest",
            )
            db.add(owner)
            db.flush()
            domains = [
                Domain(
                    name=f"{prefix} {name}",
                    description="",
                    functional_owner_id=owner.id,
                )
                for name in ("Customer", "Finance")
            ]
            db.add_all(domains)
            db.flush()
            now = datetime(2026, 10, 13, tzinfo=UTC)
            records = [
                UseCase(
                    name=f"{prefix} {index:02}",
                    description="Use case description",
                    business_objective="Retention",
                    domain_id=domains[index % 2].id,
                    use_case_owner_id=owner.id,
                    status="retired"
                    if index == 14
                    else "proposed"
                    if index == 13
                    else "active",
                    type="defensive" if index == 13 else "offensive",
                    created_at=now,
                    updated_at=now + timedelta(hours=index),
                )
                for index in range(15)
            ]
            db.add_all(records)
            db.flush()
            domain_ids = [domain.id for domain in domains]

            result = list_use_cases(
                db,
                owner,
                domain_ids=domain_ids,
                statuses=["active"],
                types=["offensive"],
                sort="name-asc",
                offset=12,
                limit=12,
            )
            assert result.total == 13
            assert [item.id for item in result.items] == [records[12].id]
            result = list_use_cases(
                db,
                owner,
                domain_ids=[domains[0].id],
                statuses=["active"],
                types=["offensive"],
                limit=100,
            )
            assert result.total == 7
            assert {item.domain_id for item in result.items} == {domains[0].id}

            for search in (
                f"{prefix} Customer",
                "discovery owner",
                owner.username,
                "Retention",
            ):
                result = list_use_cases(
                    db, owner, search=search, domain_ids=domain_ids, limit=100
                )
                assert result.total == (8 if search.endswith("Customer") else 15)

            result = list_use_cases(
                db,
                owner,
                domain_ids=domain_ids,
                statuses=["active", "proposed", "retired"],
                types=["offensive", "defensive"],
                sort="name-desc",
                limit=100,
            )
            assert result.total == 15
            assert result.items[0].id == records[14].id
            proposed = list_use_cases(
                db,
                owner,
                domain_ids=domain_ids,
                statuses=["proposed"],
                types=["defensive"],
            )
            assert proposed.total == 1
            assert proposed.items[0].id == records[13].id
            recent = list_use_cases(db, owner, domain_ids=domain_ids, sort="recent")
            assert recent.items[0].id == records[14].id
            empty = list_use_cases(
                db,
                owner,
                domain_ids=domain_ids,
                statuses=["retired"],
                types=["defensive"],
            )
            assert empty.total == 0 and empty.items == []
            literal = list_use_cases(db, owner, domain_ids=domain_ids, search="%")
            assert literal.total == 0 and literal.items == []
        finally:
            db.rollback()
