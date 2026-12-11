"""Reset a local account password using the configured Marketplace database."""

import argparse
from collections.abc import Sequence
from getpass import GetPassWarning, getpass
from warnings import catch_warnings, simplefilter

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.audit.context import AuditContext, bind_audit_context
from app.core.database.session import SessionLocal
from app.core.security import hash_password
from app.users.model import User
from app.users.oidc_settings import auth_settings
from app.users.password_policy import PASSWORD_REQUIREMENTS, LocalPassword


def reset_password(db: Session, username: str, password: str) -> None:
    # Recovery follows the same credential policy as normal account updates.
    if auth_settings().auth_mode == "oidc":
        raise ValueError(
            "Local authentication is disabled; reset passwords with the identity provider."
        )
    password = TypeAdapter(LocalPassword).validate_python(password)
    user = db.scalar(
        select(User).where(User.username == username).with_for_update(of=User)
    )
    if user is None:
        raise ValueError("No account found for that username.")
    if user.identity_provider is not None:
        raise ValueError("This account uses SSO; reset its password with the provider.")
    if user.is_disabled:
        raise ValueError(
            "This account is disabled; an administrator must re-enable it separately."
        )

    # Operators run this recovery outside any request, so the change is attributed to internal maintenance.
    bind_audit_context(
        db, AuditContext.for_system("internal-maintenance", source="system")
    )
    # The row lock makes replacement and session revocation one atomic change.
    user.password = hash_password(password)
    user.session_version += 1


def main(argv: Sequence[str] | None = None) -> int:
    # Only hidden prompts accept credentials; argument parser errors must never echo a secret.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username", help="Existing local account username")
    args, unexpected = parser.parse_known_args(argv)
    if unexpected:
        parser.exit(
            2, "Error: Supply only a username; passwords use a hidden prompt.\n"
        )
    try:
        # Fail closed when getpass would fall back to echoing input on a non-terminal stream.
        with catch_warnings():
            simplefilter("error", GetPassWarning)
            password = getpass("New password: ")
            if password != getpass("Confirm new password: "):
                parser.exit(1, "Error: Passwords do not match.\n")
        with SessionLocal() as db, db.begin():
            reset_password(db, args.username, password)
    except ValidationError:
        parser.exit(1, f"Error: {PASSWORD_REQUIREMENTS}\n")
    except ValueError as exc:
        parser.exit(1, f"Error: {exc}\n")
    except SQLAlchemyError:
        # Database exceptions can include connection details and bound credential hashes.
        parser.exit(
            1,
            "Error: Unable to reset password. Check database connectivity, "
            "permissions and migrations.\n",
        )
    except (EOFError, KeyboardInterrupt):
        parser.exit(1, "\nError: Password reset cancelled.\n")
    except GetPassWarning:
        parser.exit(1, "Error: A terminal with hidden password input is required.\n")
    print("Password reset successfully. All existing account sessions were revoked.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
