"""Bound administrator directory requests before loading user responsibilities."""

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.users.model import User
from app.users.service import list_managed_users


@pytest.mark.parametrize(
    "query",
    [
        "offset=-1",
        "limit=0",
        "limit=101",
        "role=owner",
        "account_status=enabled",
        "technical_role=administrator",
        "domain_id=0",
        "search=" + "x" * 256,
    ],
)
def test_admin_directory_rejects_invalid_page_queries(query: str) -> None:
    # Reject oversized or invalid requests before any directory counts or rows are queried.
    db = MagicMock()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: User(id=1, role="admin")
    try:
        response = TestClient(app).get(f"/api/admin/users?{query}")
        assert response.status_code == 422
        db.scalars.assert_not_called()
        db.scalar.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_admin_directory_applies_limits_and_separate_counts() -> None:
    # The ORM receives a stable limited query, never a complete workforce followed by slicing.
    db = MagicMock()
    db.scalar.side_effect = [70, 100]
    db.scalars.return_value.all.return_value = []
    result = list_managed_users(
        db, User(id=1, role="admin"), offset=25, limit=25, search="finance", domain_id=7
    )
    statement = db.scalars.call_args.args[0]
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "LIMIT 25 OFFSET 25" in sql
    assert "ORDER BY users.id" in sql
    assert "EXISTS" in sql
    assert result.total == 70
    assert result.catalogue_total == 100
    assert result.offset == 25
    assert result.limit == 25
    db.execute.assert_not_called()


def test_directory_counts_open_issues_once_for_only_the_current_page() -> None:
    # Counts enrich directory rows without issuing one Issue query per user.
    db = MagicMock()
    db.scalar.return_value = 2
    db.scalars.return_value.all.return_value = [
        User(
            id=user_id,
            username=f"user-{user_id}",
            firstname="Directory",
            lastname="Member",
            email="",
            role="guest",
            is_disabled=user_id == 2,
        )
        for user_id in (2, 3)
    ]
    issue_counts = MagicMock()
    issue_counts.all.return_value = [(2, 5)]
    product_counts = MagicMock()
    product_counts.all.return_value = [(2, 3)]
    db.execute.side_effect = [
        product_counts,
        issue_counts,
        [(2, "data_engineer", 7, "Customer Applications")],
    ]
    result = list_managed_users(db, User(id=1, role="admin"))
    assert [user.open_issue_count for user in result.items] == [5, 0]
    assert result.items[0].technical_responsibilities[0].role == "data_engineer"
    assert [user.owned_data_product_count for user in result.items] == [3, 0]
    assert db.execute.call_count == 3
    params = db.execute.call_args_list[0].args[0].compile().params
    assert list(params.values()) == [[2, 3]]
    sql = str(
        db.execute.call_args_list[1]
        .args[0]
        .compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    )
    assert "data_issue.owner_id IN (2, 3)" in sql
    assert "data_issue.status != 'CLOSED'" in sql
    assert "GROUP BY data_issue.owner_id" in sql


@pytest.mark.parametrize("offset,limit", [(-1, 25), (0, 0), (0, 101)])
def test_service_also_rejects_unbounded_pages(offset: int, limit: int) -> None:
    # Alternate service callers cannot bypass the directory's per-request limit.
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        list_managed_users(db, User(id=1, role="admin"), offset=offset, limit=limit)
    assert error.value.status_code == 422
    db.scalars.assert_not_called()


def test_admin_directory_filters_account_status_before_pagination() -> None:
    # Status filters apply in the paginated database query, not to an incomplete page in the UI.
    db = MagicMock()
    db.scalar.side_effect = [4, 10]
    db.scalars.return_value.all.return_value = []
    list_managed_users(
        db, User(id=1, role="admin"), account_status="disabled", offset=25, limit=25
    )
    statement = db.scalars.call_args.args[0]
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "users.is_disabled IS true" in sql
    assert "LIMIT 25 OFFSET 25" in sql


def test_service_checks_administrator_before_directory_queries() -> None:
    # An ordinary signed-in user must not learn administrator-only counts or records.
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        list_managed_users(db, User(id=1, role="guest"))
    assert error.value.status_code == 403
    db.scalar.assert_not_called()
    db.scalars.assert_not_called()
    db.execute.assert_not_called()
