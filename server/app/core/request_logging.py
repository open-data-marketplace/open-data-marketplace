"""Correlate HTTP responses and report their lifecycle at the ASGI boundary."""

from asyncio import CancelledError
from logging import ERROR
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.requests import ClientDisconnect, Request
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from structlog import is_configured
from structlog.contextvars import bind_contextvars, reset_contextvars
from structlog.stdlib import get_logger

from app.core.frontend import ClientBuild
from app.core.logging import mark_http_exception_reported
from app.core.security_headers import BROWSER_SECURITY_HEADERS

logger = get_logger(__name__)
REQUEST_ID = "marketplace_request_id"
REQUEST_ID_HEADER = "X-Request-ID"


def _route(scope: Scope, status: int | None, mcp_app: ASGIApp | None) -> str:
    # Routing supplies templates and mount identities. A request target is never a fallback.
    if isinstance(template := getattr(scope.get("route"), "path", None), str):
        return template
    endpoint = scope.get("endpoint")
    if isinstance(endpoint, ClientBuild):
        return "static"
    if endpoint is not None and endpoint is mcp_app:
        return "mcp"
    if endpoint is None and status in (403, 421, 429):
        return "early_denial"
    return "unmatched" if endpoint is None else "untemplated"


def _outcome(status: int | None) -> str:
    # Expected HTTP statuses stay at INFO and carry only a bounded classification.
    if status is None:
        return "interrupted"
    if status >= 500:
        return "server_error"
    if status >= 400:
        return "client_error"
    if status >= 300:
        return "redirect"
    return "success"


async def request_error_response(
    request: Request, _error: Exception
) -> PlainTextResponse:
    # Starlette sends this only before response start and still re-raises the exception.
    request_id = request.scope.get("state", {}).get(REQUEST_ID)
    headers = BROWSER_SECURITY_HEADERS.copy()
    if request_id:
        headers[REQUEST_ID_HEADER] = request_id
    return PlainTextResponse("Internal Server Error", status_code=500, headers=headers)


class RequestLoggingMiddleware:
    def __init__(self, app: ASGIApp, *, mcp_app: ASGIApp | None = None) -> None:
        # The mounted app's identity lets us classify MCP without reading its URI.
        self.app = app
        self.mcp_app = mcp_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # WebSocket and lifespan traffic retain their original ASGI callables.
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        state = scope.setdefault("state", {})
        request_id = state.get(REQUEST_ID)
        if request_id is None:
            request_id = state[REQUEST_ID] = uuid4().hex
        tokens = bind_contextvars(correlation_id=request_id)
        started = perf_counter()
        status: int | None = None
        finished = disconnected = False
        send_error: OSError | None = None
        outcome = None

        async def observe_receive() -> Message:
            # Observe only messages the application already requested, never drain a body.
            nonlocal disconnected
            message = await receive()
            if message["type"] == "http.disconnect":
                disconnected |= not finished
            return message

        async def observe_send(message: Message) -> None:
            # Leave response content untouched and preserve the original ASGI send errors.
            nonlocal status, finished, send_error
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            try:
                await send(message)
            except OSError as error:
                send_error = error
                raise
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body" and not message.get(
                "more_body"
            ):
                finished = True
            elif message["type"] == "http.response.pathsend":
                finished = True

        try:
            await self.app(scope, observe_receive, observe_send)
        except CancelledError:
            outcome = "interrupted"
            raise
        except Exception as error:
            if isinstance(error, ClientDisconnect) or error is send_error:
                outcome = "interrupted"
            else:
                # The enclosing Starlette error handler owns a fresh 500 response when headers were not sent.
                outcome = "interrupted" if status is not None else "server_error"
                if status is None:
                    status = 500
                # Only the configured renderer can safely log exception details.
                if is_configured() and logger.isEnabledFor(ERROR):
                    logger.exception(
                        "http.request_failed",
                        method=scope["method"],
                        route=_route(scope, status, self.mcp_app),
                        status_code=status,
                        error_type=type(error).__name__,
                    )
                    mark_http_exception_reported(error)
            raise
        finally:
            try:
                # Direct ASGI callers can bypass startup, so receipts also require safe logging.
                if is_configured():
                    logger.info(
                        "http.request_completed",
                        method=scope["method"],
                        route=_route(scope, status, self.mcp_app),
                        status_code=status,
                        duration_ms=round((perf_counter() - started) * 1000, 3),
                        outcome=outcome
                        or (
                            "interrupted"
                            if disconnected or not finished
                            else _outcome(status)
                        ),
                    )
            finally:
                reset_contextvars(**tokens)
