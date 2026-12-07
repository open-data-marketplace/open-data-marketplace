"""Shared actionable semantic errors without dependencies on generator or API orchestration."""

from fastapi import HTTPException


def invalid(code: str, path: str, message: str) -> HTTPException:
    # Expose stable error codes and catalogue paths, without raw SQL or connection details.
    return HTTPException(
        422,
        detail=[
            {"layer": "marketplace", "code": code, "path": path, "message": message}
        ],
    )
