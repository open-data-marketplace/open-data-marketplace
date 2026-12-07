"""Same-origin browser writes; CORS is deliberately not enabled."""

from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.users.oidc_settings import auth_settings


class CsrfMiddleware:
    def __init__(self, app: ASGIApp):
        # Protect every browser write, including login and logout.
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        # Safe navigations include the state-validated OIDC callback.
        if scope["type"] == "http" and scope["method"] not in {
            "GET",
            "HEAD",
            "OPTIONS",
        }:
            request = Request(scope)
            settings = auth_settings()
            # A reverse proxy's path prefix is routing information, outside the browser origin.
            url = request.base_url
            allowed = {f"{url.scheme}://{url.netloc}"}
            if settings.oidc_enabled:
                allowed.add(settings.oidc_frontend_url.rstrip("/"))
                callback = urlsplit(settings.oidc_redirect_uri)
                allowed.add(f"{callback.scheme}://{callback.netloc}")
            origin = request.headers.get("origin")
            referer = request.headers.get("referer")
            if not origin and referer:
                parsed = urlsplit(referer)
                origin = f"{parsed.scheme}://{parsed.netloc}"
            # Browser simple requests cannot supply this header without CORS preflight.
            browser_cross_site = request.headers.get("sec-fetch-site") == "cross-site"
            if (
                (origin and origin not in allowed)
                or browser_cross_site
                or (
                    "marketplace_session" in request.cookies
                    and not origin
                    and request.headers.get("x-marketplace-csrf") != "1"
                )
            ):
                await JSONResponse(
                    {"detail": "Request origin could not be verified"}, status_code=403
                )(scope, receive, send)
                return
        await self.app(scope, receive, send)
