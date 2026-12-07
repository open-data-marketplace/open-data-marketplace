"""Authenticate upload routes before reading their bounded request bodies."""

from collections.abc import Awaitable, Callable
from functools import lru_cache
from tempfile import SpooledTemporaryFile

from fastapi import HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.routing import APIRoute
from starlette.applications import Starlette
from starlette.requests import ClientDisconnect
from starlette.types import Message

from app.core.dependencies import CurrentUser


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
