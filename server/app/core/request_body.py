"""Authenticate upload routes before reading their bounded request bodies."""

from collections.abc import Awaitable, Callable
from functools import lru_cache
from tempfile import SpooledTemporaryFile

from fastapi import HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.routing import APIRoute
from starlette.applications import Starlette
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.dependencies import CurrentUser


class RequestBodyLimitMiddleware:
    """Bound pre-authentication body memory across simultaneous API requests."""

    def __init__(
        self,
        app: ASGIApp,
        max_body_bytes: int = 32 * 1024 * 1024,
        max_concurrent: int = 4,
    ) -> None:
        # Retain the deployment upload ceiling while bounding aggregate in-flight work.
        self.app = app
        self.max_body_bytes = max_body_bytes
        self.capacity_bytes = max_body_bytes * max_concurrent
        self.reserved_bytes = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Body-free navigation and streaming reads do not occupy upload capacity.
        if scope["type"] != "http" or scope["method"] in {"GET", "HEAD", "OPTIONS"}:
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        # JSON objects expand further during validation; reserve the larger allowance for binary uploads.
        media_type = (
            headers.get(b"content-type", b"application/json")
            .split(b";", 1)[0]
            .strip()
            .lower()
        )
        maximum = (
            min(self.max_body_bytes, 8 * 1024 * 1024)
            if media_type == b"application/json" or media_type.endswith(b"+json")
            else self.max_body_bytes
        )
        try:
            length = int(headers.get(b"content-length", b"0"))
        except ValueError:
            length = -1
        status = 400 if length < 0 else 413 if length > maximum else 0
        if status:
            await JSONResponse(
                {
                    "detail": "Request body capacity exceeded"
                    if status != 400
                    else "Invalid Content-Length"
                },
                status_code=status,
                headers={"Retry-After": "5", "Cache-Control": "no-store"},
            )(scope, receive, send)
            return
        # Charge received bytes, not advertised lengths, so slow or body-free writes cannot reserve unused memory.
        reservation = 0
        size = 0
        body_rejection = 0
        response_started = False
        replaced = False

        async def bounded_receive() -> Message:
            # Count streamed bytes as well as declared lengths; chunked bodies share the same limit.
            nonlocal size, reservation, body_rejection
            message = await receive()
            if message["type"] == "http.request":
                size += len(message.get("body", b""))
                if size > maximum:
                    body_rejection = 413
                    raise HTTPException(413, "Request body exceeds the upload limit")
                # JSON parsing has a larger memory allowance per byte; all live bodies share one aggregate budget.
                required = (size * self.max_body_bytes + maximum - 1) // maximum
                extra = max(0, required - reservation)
                if self.reserved_bytes + extra > self.capacity_bytes:
                    body_rejection = 429
                    raise HTTPException(429, "Request body capacity exceeded")
                self.reserved_bytes += extra
                reservation += extra
            return message

        async def bounded_send(message: Message) -> None:
            # Inner middleware may translate receive failures to a generic parse error; retain the deliberate size refusal.
            nonlocal response_started, replaced
            if body_rejection and not response_started:
                response_started = replaced = True
                await JSONResponse(
                    {
                        "detail": "Request body exceeds the upload limit"
                        if body_rejection == 413
                        else "Request body capacity exceeded"
                    },
                    status_code=body_rejection,
                    headers={
                        "Cache-Control": "no-store",
                        **({"Retry-After": "5"} if body_rejection == 429 else {}),
                    },
                )(scope, receive, send)
                return
            if not replaced:
                if message["type"] == "http.response.start":
                    response_started = True
                await send(message)

        try:
            await self.app(scope, bounded_receive, bounded_send)
        except Exception:
            # Only a measured body-budget refusal is normalized here; unrelated application failures keep their original handling.
            if not body_rejection or (response_started and not replaced):
                raise
            if not replaced:
                await bounded_send(
                    {"type": "http.response.start", "status": 413, "headers": []}
                )
        finally:
            # Disconnects and application failures must always return capacity to other callers.
            self.reserved_bytes -= reservation


def authenticate_browser_upload(actor: CurrentUser) -> None:
    # Browser upload admission uses the same session checks as its write handler.
    return None


class AuthenticatedUploadRoute(APIRoute):
    max_upload_bytes: int
    upload_limit_message: str | dict[str, str]
    upload_paths: tuple[str, ...] = ()
    authenticate_upload = staticmethod(authenticate_browser_upload)

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        # FastAPI reads declared request bodies before dependencies, so authenticate via a body-free route first.
        original = super().get_route_handler()
        if (
            self.body_field is None
            or "POST" not in (self.methods or ())
            or self.upload_paths
            and not self.path.endswith(self.upload_paths)
        ):
            return original

        @lru_cache(maxsize=1)
        def admission_for(app: Starlette):
            # Included routes inherit the active FastAPI application's dependency overrides.
            return APIRoute(
                self.path,
                self.authenticate_upload,
                methods=["POST"],
                dependency_overrides_provider=app,
            ).get_route_handler()

        async def bounded_upload(request: Request) -> Response:
            await admission_for(request.app)(request)
            # Spool admitted bodies to disk and replay bounded chunks into the normal typed handler.
            with SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b") as spool:
                size = 0
                try:
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > self.max_upload_bytes:
                            raise HTTPException(413, self.upload_limit_message)
                        if chunk:
                            await run_in_threadpool(spool.write, chunk)
                except ClientDisconnect:
                    raise HTTPException(400, "Upload interrupted") from None
                await run_in_threadpool(spool.seek, 0)
                remaining = size

                async def receive() -> Message:
                    # Later receives retain the original server disconnect semantics.
                    nonlocal remaining
                    if remaining < 0:
                        return await request.receive()
                    chunk = await run_in_threadpool(spool.read, 64 * 1024)
                    remaining -= len(chunk)
                    more = remaining > 0
                    if not more:
                        remaining = -1
                    return {"type": "http.request", "body": chunk, "more_body": more}

                return await original(Request(request.scope, receive))

        return bounded_upload
