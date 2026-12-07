"""Verify the activity overlay against rollback-isolated PostgreSQL demo identities."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database.session import engine
from app.users.model import User
from scripts.seed_demo_user_activity import SeedResult, build_plan, seed
from scripts.seed_reference_data import DOMAINS

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)

NOW = datetime(2026, 10, 28, 12, tzinfo=UTC)


@pytest.fixture
def db(mysql_catalogue) -> Generator[Session, None, None]:
    """Protect the test schema with an outer rollback, including committed seed writes."""
    isolated, _config = mysql_catalogue
    with (
        isolated.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
            autoflush=False,
        ) as session,
    ):
        try:
            yield session
        finally:
            transaction.rollback()


def create_demo_users(db: Session) -> None:
    """Set up only the exact prerequisite identities, without unrelated catalogue seeds."""
    with db.begin():
        for item in build_plan(NOW):
            db.add(
                User(
                    username=item.username,
                    firstname=item.firstname,
                    lastname=item.lastname,
                    email=item.email,
                    password="unchanged-demo-hash",
                    role="guest",
                    session_version=3,
                )
            )


def test_overlay_preserves_other_accounts_and_rebases_without_session_churn(
    db: Session,
) -> None:
    """Status transitions revoke sessions once; reruns only refresh relative dates."""
    create_demo_users(db)
    unrelated_name = f"operator_{uuid4().hex}"
    with db.begin():
        unrelated = User(
            username=unrelated_name,
            email=f"{unrelated_name}@example.test",
            password="unchanged-admin-hash",
            role="admin",
            session_version=9,
            last_login_at=datetime(2026, 1, 1),
        )
        db.add(unrelated)
    assert seed(db, now=NOW) == SeedResult(
        recent=4 * len(DOMAINS), inactive=len(DOMAINS), disabled=len(DOMAINS)
    )

    with db.begin():
        for item in build_plan(NOW):
            user = db.scalars(select(User).where(User.username == item.username)).one()
            assert user.is_disabled == item.is_disabled
            assert user.last_login_at == item.last_login_at
            assert user.session_version == (4 if item.is_disabled else 3)
            assert user.password == "unchanged-demo-hash"
            assert (user.firstname, user.lastname, user.email, user.role) == (
                item.firstname,
                item.lastname,
                item.email,
                "guest",
            )
        db.refresh(unrelated)
        assert not unrelated.is_disabled
        assert unrelated.last_login_at == datetime(2026, 1, 1)
        assert unrelated.session_version == 9

    assert seed(db, now=NOW) == SeedResult(
        recent=4 * len(DOMAINS), inactive=len(DOMAINS), disabled=len(DOMAINS)
    )
    seed(db, now=NOW + timedelta(days=365))
    with db.begin():
        for item in build_plan(NOW + timedelta(days=365)):
            user = db.scalars(select(User).where(User.username == item.username)).one()
            assert user.last_login_at == item.last_login_at
            assert user.session_version == (4 if item.is_disabled else 3)


@pytest.mark.parametrize(
    "conflict", ["missing", "admin", "external", "email_collision"]
)
def test_invalid_prerequisites_leave_all_account_activity_unchanged(
    db: Session, conflict: str
) -> None:
    """A conflicting final identity must prevent changes to every earlier demo user."""
    create_demo_users(db)
    plan = build_plan(NOW)
    with db.begin():
        last = db.scalars(select(User).where(User.username == plan[-1].username)).one()
        if conflict == "missing":
            db.delete(last)
        elif conflict == "admin":
            last.role = "admin"
        elif conflict == "external":
            last.identity_provider = "google"
        else:
            db.add(
                User(
                    username=f"collision_{uuid4().hex}",
                    email=last.email,
                    password="unchanged-hash",
                )
            )
    with pytest.raises(
        RuntimeError, match="Missing demo user|Conflicting demo identity"
    ):
        seed(db, now=NOW)
    with db.begin():
        users = list(
            db.scalars(
                select(User).where(User.username.in_([item.username for item in plan]))
            )
        )
        assert all(user.last_login_at is None for user in users)
        assert all(not user.is_disabled and user.session_version == 3 for user in users)


def test_reactivation_revokes_existing_sessions(db: Session) -> None:
    """Reapplying the demo plan cannot restore a session from before a manual suspension."""
    create_demo_users(db)
    with db.begin():
        first = db.scalars(
            select(User).where(User.username == build_plan(NOW)[0].username)
        ).one()
        first.is_disabled = True
    seed(db, now=NOW)
    with db.begin():
        db.refresh(first)
        assert not first.is_disabled
        assert first.session_version == 4
