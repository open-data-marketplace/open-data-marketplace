"""Seed five demo people and Domain roles for the International domain.

Usage (only against an isolated development or test database):

    DB_NAME=marketplace_dev uv run python -m scripts.international_domain_fixtures --confirm

All accounts use the development-only password ``fixture-password``.
"""

from __future__ import annotations

import argparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database.session import SessionLocal, engine
from app.core.security import hash_password
from app.domains.model import Domain
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

FIXTURE_PASSWORD = "fixture-password"
DEMO_USERS = (
    (
        "demo_international_owner",
        "International",
        "Domain Owner",
        "guest",
        "data_domain_owner",
    ),
    ("demo_international_lead_1", "Alex", "Morgan", "guest", "lead_data_steward"),
    ("demo_international_lead_2", "Taylor", "Jordan", "guest", "lead_data_steward"),
    ("demo_international_steward_1", "Casey", "Rivera", "guest", "steward"),
    ("demo_international_steward_2", "Jamie", "Lee", "guest", "steward"),
)


def _existing_fixture_users(db: Session) -> dict[str, User]:
    usernames = [fixture[0] for fixture in DEMO_USERS]
    return {
        user.username: user
        for user in db.scalars(select(User).where(User.username.in_(usernames))).all()
    }


def _already_seeded(db: Session, domain: Domain, users: dict[str, User]) -> bool:
    if len(users) != len(DEMO_USERS):
        return False

    owner = users[DEMO_USERS[0][0]]
    if domain.functional_owner_id != owner.id or owner.role != "guest":
        return False

    for username, _, _, account_role, assignment_role in DEMO_USERS:
        user = users[username]
        if user.role != account_role:
            return False
        assignment = db.scalar(
            select(UserDomainResponsibility).where(
                UserDomainResponsibility.domain_id == domain.id,
                UserDomainResponsibility.user_id == user.id,
                UserDomainResponsibility.role == assignment_role,
            )
        )
        if assignment is None:
            return False
    return True


def seed(db: Session) -> bool:
    """Seed the fixture in one transaction; return False when already present."""
    domains = list(
        db.scalars(select(Domain).where(Domain.name == "International")).all()
    )
    if len(domains) != 1:
        raise RuntimeError(
            f"Expected exactly one International domain; found {len(domains)}."
        )
    domain = domains[0]
    users = _existing_fixture_users(db)
    if users:
        if _already_seeded(db, domain, users):
            return False
        raise RuntimeError(
            "Some International demo users already exist but the fixture is incomplete "
            "or differs from the requested setup; no changes were made."
        )

    password_hash = hash_password(FIXTURE_PASSWORD)
    records = {
        username: User(
            username=username,
            firstname=firstname,
            lastname=lastname,
            email=f"{username}@example.test",
            password=password_hash,
            role=account_role,
        )
        for username, firstname, lastname, account_role, _ in DEMO_USERS
    }
    db.add_all(records.values())
    db.flush()

    domain.functional_owner_id = records[DEMO_USERS[0][0]].id
    db.add_all(
        UserDomainResponsibility(
            domain_id=domain.id,
            user_id=records[username].id,
            role=assignment_role,
            created_by_user_id=records[DEMO_USERS[0][0]].id,
        )
        for username, _, _, _, assignment_role in DEMO_USERS
    )
    db.commit()
    return True


def main() -> None:
    assert __doc__ is not None
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--confirm", action="store_true", help="actually write data")
    args = parser.parse_args()

    database_name = engine.url.database or ""
    if not database_name.endswith(("_dev", "_test")):
        raise SystemExit(
            f"Refusing to seed database {database_name!r}: name must end in _dev/_test."
        )
    if not args.confirm:
        raise SystemExit(f"Would seed {database_name!r}. Re-run with --confirm.")

    with SessionLocal() as db:
        created = seed(db)
    if created:
        print(
            "Created five demo users for International. "
            f"Password for all accounts: {FIXTURE_PASSWORD}"
        )
    else:
        print("International demo users are already seeded; no changes made.")


if __name__ == "__main__":
    main()
