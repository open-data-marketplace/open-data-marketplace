"""Optimistic-concurrency check shared by services that expose an ETag token."""

from fastapi import HTTPException


def check_row_version(
    current: int, expected: int | None, entity: str, required: bool = True
) -> None:
    if expected is None:
        if required:
            raise HTTPException(
                status_code=428,
                detail=f"If-Match header with the {entity} ETag is required",
            )
        return
    if current != expected:
        raise HTTPException(
            status_code=412, detail=f"{entity.capitalize()} was changed by someone else"
        )
