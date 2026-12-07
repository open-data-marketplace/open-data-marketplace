"""Overlay account status and relative login dates on the reference demo users.

Run after scripts.seed_reference_data:

    uv run python -m scripts.seed_demo_user_activity \
        --database-name marketplace --confirm
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.audit.context import AuditContext, bind_audit_context
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.users.model import User
from scripts.seed_reference_data import DOMAINS, email, username


@dataclass(frozen=True)
class AccountActivity:
    username: str
    firstname: str
    lastname: str
    email: str
    is_disabled: bool
    last_login_at: datetime


@dataclass(frozen=True)
class SeedResult:
    recent: int
    inactive: int
    disabled: int


def build_plan(now: datetime) -> tuple[AccountActivity, ...]:
    """Keep the same demo people in each cohort, using the run's UTC reference time."""
    if now.utcoffset() is None:
        raise ValueError("The reference time must be timezone-aware.")
    reference = now.astimezone(UTC).replace(tzinfo=None, microsecond=0)
    plan: list[AccountActivity] = []
    for domain_index, domain in enumerate(DOMAINS):
        # Owners and leads stay usable; the final steward demonstrates suspended access.
        ages = (
            timedelta(hours=2 + domain_index * 3),
            timedelta(days=1 + domain_index % 3),
            timedelta(days=5 + domain_index),
            timedelta(days=min(29, 18 + domain_index)),
            timedelta(days=31 + domain_index * 7),
            timedelta(days=45 + domain_index * 9),
        )
        if len(domain.people) != len(ages):
            raise RuntimeError("The activity overlay expects six people per domain.")
        for position, (firstname, lastname) in enumerate(domain.people):
            plan.append(
                AccountActivity(
                    username=username(domain, position),
                    firstname=firstname,
                    lastname=lastname,
                    email=email(firstname, lastname),
                    is_disabled=position == 5,
                    last_login_at=reference - ages[position],
                )
            )
    return tuple(plan)


def seed(db: Session, *, now: datetime | None = None) -> SeedResult:
    """Validate all demo identities before atomically refreshing only account activity."""
    reference = now if now is not None else datetime.now(UTC)
    plan = build_plan(reference)
    with db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        # Lock identities so concurrent account changes cannot bypass session revocation.
        users = list(
            db.scalars(
                select(User)
                .where(
                    or_(
                        User.username.in_([item.username for item in plan]),
                        User.email.in_([item.email for item in plan]),
                    )
                )
                .order_by(User.id)
                .with_for_update(of=User)
            )
        )
        by_username = {user.username: user for user in users}
        for item in plan:
            user = by_username.get(item.username)
            if user is None:
                raise RuntimeError(
                    f"Missing demo user {item.username!r}; run scripts.seed_reference_data first."
                )
            if (
                user.firstname != item.firstname
                or user.lastname != item.lastname
                or user.email != item.email
                or user.role != "guest"
                or user.identity_provider is not None
                or user.external_tenant_id is not None
                or user.external_subject_id is not None
                or any(
                    other.id != user.id and other.email == item.email for other in users
                )
            ):
                raise RuntimeError(
                    f"Conflicting demo identity {item.username!r}; no activity was changed."
                )

        for item in plan:
            user = by_username[item.username]
            if user.is_disabled != item.is_disabled:
                # Both suspension and reactivation invalidate previously issued cookies.
                user.session_version += 1
                user.is_disabled = item.is_disabled
            user.last_login_at = item.last_login_at

    cutoff = reference.astimezone(UTC).replace(tzinfo=None) - timedelta(days=30)
    return SeedResult(
        recent=sum(
            not item.is_disabled and item.last_login_at >= cutoff for item in plan
        ),
        inactive=sum(
            not item.is_disabled and item.last_login_at < cutoff for item in plan
        ),
        disabled=sum(item.is_disabled for item in plan),
    )


def main() -> None:
    """Require an acknowledged development database before changing demo access."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-name", required=True)
    parser.add_argument(
        "--confirm", action="store_true", help="write the activity overlay"
    )
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("Demo user activity seeds cannot run in production.")
    database_name = engine.url.database
    if not database_name or args.database_name != database_name:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    if not args.confirm:
        raise SystemExit(f"Would seed {database_name!r}. Re-run with --confirm.")
    with SessionLocal() as db:
        result = seed(db)
    print(
        f"Populated demo account activity: {result.recent} recent enabled, "
        f"{result.inactive} inactive enabled (>30 days), {result.disabled} disabled. "
        "Login dates are relative to this run's current UTC time."
    )


if __name__ == "__main__":
    main()
