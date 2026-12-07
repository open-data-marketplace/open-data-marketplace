"""Minimal authorization prerequisites for fixtures using real policy publication."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.users.model import User
from scripts.seed_bootstrap import ADMIN_USERNAME


def seed_policy_administrator(db: Session) -> None:
    """Provide the administrator normally created by the complete demo bootstrap."""
    with db.begin():
        if db.scalar(select(User.id).where(User.username == ADMIN_USERNAME)) is None:
            db.add(
                User(
                    username=ADMIN_USERNAME,
                    email="john.doe@example.test",
                    firstname="John",
                    lastname="Doe",
                    password="unused-test-hash",
                    role="admin",
                    is_disabled=False,
                )
            )
