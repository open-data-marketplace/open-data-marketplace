"""Provision the first local administrator through an operator-only terminal."""

import argparse
import sys
from getpass import getpass

from pydantic import ValidationError
from sqlalchemy import select, text

from app.audit.context import AuditContext, bind_audit_context
from app.core.database import model_registry  # noqa: F401
from app.core.database.migrations import require_current_revision
from app.core.database.session import SessionLocal
from app.core.security import hash_password
from app.users.model import User
from app.users.schemas import DBModel


def main() -> None:
    # Accept a password only on the interactive terminal and reuse the account policy.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    parser.add_argument("email")
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read one password from a protected pipe",
    )
    args = parser.parse_args()
    if args.password_stdin:
        password = sys.stdin.readline(1025).removesuffix("\n")
    else:
        if not sys.stdin.isatty():
            parser.error("Use an interactive terminal or --password-stdin")
        password = getpass("Administrator password: ")
        if password != getpass("Repeat password: "):
            parser.error("Passwords do not match")
    try:
        account = DBModel(
            username=args.username,
            email=args.email,
            password=password,
        )
    except ValidationError:
        parser.error("Account or password did not meet the local account policy")
    require_current_revision()
    with SessionLocal.begin() as db:
        # Serialize first-admin creation and leave all existing identities intact.
        db.execute(text("SELECT pg_advisory_xact_lock(486273318)"))
        if db.scalar(select(User.id).where(User.role == "admin").limit(1)) is not None:
            parser.error("An administrator already exists")
        if db.scalar(select(User.id).where(User.username == account.username)):
            parser.error("That username already exists")
        bind_audit_context(
            db, AuditContext.for_system("internal-maintenance", source="system")
        )
        db.add(
            User(
                username=account.username,
                email=account.email,
                password=hash_password(account.password),
                role="admin",
            )
        )
    print("Administrator created")


if __name__ == "__main__":
    main()
