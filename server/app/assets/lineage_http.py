"""Bound import request bodies and keep rejected document values out of HTTP diagnostics."""

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from starlette.responses import JSONResponse

from app.core.config import lineage_import_max_bytes


class LineageRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        # Use the normal FastAPI dependency and OpenAPI pipeline after safe transport checks.
        original = super().get_route_handler()

        async def safe_import(request: Request) -> Response:
            # Bound the wire body before deserialization, allowing JSON escaping and mappings.
            if request.method in {"POST", "PUT"}:
                chunks = []
                size = 0
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > lineage_import_max_bytes() * 6 + 100_000:
                        return JSONResponse(
                            {"detail": "The lineage request exceeds the upload limit."},
                            status_code=413,
                        )
                    chunks.append(chunk)
                request._body = b"".join(chunks)
            try:
                return await original(request)
            except RequestValidationError as error:
                # FastAPI's default includes rejected values, which might contain URI credentials.
                return JSONResponse(
                    {
                        "detail": [
                            {
                                "code": "INVALID_REQUEST",
                                "path": ".".join(map(str, item["loc"])),
                                "message": "Missing or invalid request field.",
                            }
                            for item in error.errors()
                        ]
                    },
                    status_code=422,
                )

        return safe_import
