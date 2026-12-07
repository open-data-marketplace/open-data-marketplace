"""Describe safe HTTP errors without returning submitted credentials or documents."""

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from starlette.responses import JSONResponse


class HttpErrorResponse(BaseModel):
    # Expected application failures expose an actionable message only.
    detail: str


class RequestValidationIssue(BaseModel):
    # Identify the invalid field without copying its value or the surrounding request.
    loc: list[str | int]
    msg: str
    type: str


class RequestValidationResponse(BaseModel):
    # Keep the familiar FastAPI error structure for browser and generated clients.
    detail: list[RequestValidationIssue]


async def safe_request_validation_error(
    request: Request, error: Exception
) -> JSONResponse:
    # Starlette's handler interface is generic; registration limits this handler to validation failures.
    assert isinstance(error, RequestValidationError)
    # Model-level failures can include the entire body, including passwords and confirmation fields.
    result = RequestValidationResponse(
        detail=[
            RequestValidationIssue(
                loc=list(issue["loc"]), msg=issue["msg"], type=issue["type"]
            )
            for issue in error.errors()
        ]
    )
    return JSONResponse(status_code=422, content=result.model_dump(mode="json"))
