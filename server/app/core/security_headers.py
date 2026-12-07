"""Browser response defaults for the application and its mounted transports."""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

BROWSER_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "frame-ancestors 'none'",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


class BrowserSecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        # Cover application responses even when an operator uses a different HTTPS proxy.
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Set the baseline at response start without buffering streaming content.
        async def send_with_security_headers(message: Message) -> None:
            # Preserve endpoint-specific policies such as the OIDC callback's no-referrer.
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in BROWSER_SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, send_with_security_headers)
