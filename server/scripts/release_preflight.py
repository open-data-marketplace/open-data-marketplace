"""Read-only compatibility gate; migration operators must upgrade before activation."""

import json
import sys


def main() -> int:
    # Never persist readiness: every invocation checks the live release and database.
    try:
        from app.core.database.migrations import (
            MigrationCompatibilityError,
            require_current_revision,
        )
    except (ImportError, RuntimeError, ValueError, OSError):
        print(
            json.dumps(
                {
                    "ready": False,
                    "error": "Cannot load preflight. Check database configuration, "
                    "artifact dependencies, alembic.ini and migrations.",
                }
            ),
            file=sys.stderr,
        )
        return 1
    try:
        revisions = require_current_revision()
    except MigrationCompatibilityError as error:
        print(json.dumps({"ready": False, "error": str(error)}), file=sys.stderr)
        return 1
    print(json.dumps({"ready": True, "required_revisions": revisions}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
