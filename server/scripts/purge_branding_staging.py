"""Remove abandoned, never-activated branding uploads older than 24 hours."""

from app.branding.service import cleanup_staged
from app.core.database import model_registry as _models  # noqa: F401
from app.core.database.session import SessionLocal


def main() -> None:
    # Operators may schedule this job; activated assets are deliberately retained for old browser URLs.
    with SessionLocal() as db:
        cleanup_staged(db)
        db.commit()


if __name__ == "__main__":
    main()
