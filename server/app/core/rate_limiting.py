"""Bound authentication and expensive API traffic before allocating business resources."""

import hashlib
import math
import os
import re
from collections import OrderedDict, deque
from collections.abc import Callable
from functools import lru_cache
from threading import Lock
from time import monotonic

from pydantic import BaseModel, Field, ValidationError
from starlette._utils import get_route_path
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.dependencies import SESSION_COOKIE
from app.core.environment import environment_value
from app.core.security import read_session_claims


class RateLimitSettings(BaseModel):
    # Per-minute limits remain positive; disabling protection requires an explicit code/deployment decision.
    requests_per_minute: int = Field(default=60, ge=1, le=60000)
    auth_requests_per_minute: int = Field(default=10, ge=1, le=60000)
    expensive_requests_per_minute: int = Field(default=20, ge=1, le=60000)
    global_requests_per_minute: int = Field(default=600, ge=1, le=600000)


def rate_limit_settings() -> RateLimitSettings:
    # One base setting can tighten every category; specific overrides allow deliberate tuning.
    names = {
        "requests_per_minute": "RATE_LIMIT_REQUESTS_PER_MINUTE",
        "auth_requests_per_minute": "AUTH_RATE_LIMIT_REQUESTS_PER_MINUTE",
        "expensive_requests_per_minute": "EXPENSIVE_RATE_LIMIT_REQUESTS_PER_MINUTE",
        "global_requests_per_minute": "GLOBAL_RATE_LIMIT_REQUESTS_PER_MINUTE",
    }
    try:
        values = {
            field: os.environ[name]
            for field, name in names.items()
            if environment_value(name)
        }
        settings = RateLimitSettings.model_validate(values)
        updates = {}
        for field in ("auth_requests_per_minute", "expensive_requests_per_minute"):
            if not environment_value(names[field]):
                updates[field] = min(
                    getattr(settings, field), settings.requests_per_minute
                )
        return settings.model_copy(update=updates)
    except ValidationError:
        raise RuntimeError(
            "Invalid API rate-limit configuration: requests per minute must be positive integers within documented bounds"
        ) from None


class RequestThrottle:
    def __init__(
        self,
        settings: RateLimitSettings,
        clock: Callable[[], float] = monotonic,
        max_buckets: int = 10000,
    ) -> None:
        # Bound both traffic and tracking memory; a full active registry rejects new callers safely.
        self.settings = settings
        self.clock = clock
        self.max_buckets = max_buckets
        self.buckets: OrderedDict[str, deque[float]] = OrderedDict()
        self.lock = Lock()

    def admit(self, limits: list[tuple[str, int]]) -> int:
        # Check and reserve all budgets atomically across threads and concurrent requests.
        with self.lock:
            now = self.clock()
            cutoff = now - 60
            while self.buckets:
                oldest = next(iter(self.buckets.values()))
                if oldest and oldest[-1] > cutoff:
                    break
                self.buckets.popitem(last=False)
            if (
                len(self.buckets) + sum(key not in self.buckets for key, _ in limits)
                > self.max_buckets
            ):
                return 60
            retry = 0
            for key, maximum in limits:
                bucket = self.buckets.get(key)
                if bucket is None:
                    continue
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
                if len(bucket) >= maximum:
                    retry = max(retry, math.ceil(bucket[0] + 60 - now))
            if retry:
                return max(1, retry)
            for key, _ in limits:
                self.buckets.setdefault(key, deque()).append(now)
                self.buckets.move_to_end(key)
            return 0


@lru_cache
def request_throttle() -> RequestThrottle:
    # Share a single process budget across direct routes, /api aliases and the MCP mount.
    return RequestThrottle(rate_limit_settings())


def _canonical_route_path(path: str) -> str:
    # Configured mounts and incoming API aliases must identify the same protected work.
    path = path.rstrip("/")
    return path[4:] if path.startswith("/api/") else path


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp, mcp_path: str = "/mcp") -> None:
        # HTTP-level protection covers FastAPI and mounted FastMCP without buffering streaming bodies.
        self.app = app
        self.mcp_path = mcp_path.rstrip("/")
        self.canonical_mcp_path = _canonical_route_path(mcp_path)

    def category(self, path: str, method: str) -> str | None:
        # All sensitive aliases share category budgets instead of granting a fresh allowance per URL.
        mount_path = path.rstrip("/")
        path = _canonical_route_path(path)
        # Application scanning has bounded submissions and polling, including /api aliases.
        if method == "POST" and path == "/application/catalog-scan-jobs":
            return "catalog_submit"
        if method == "GET" and (
            path == "/application/scan-scope"
            or re.fullmatch(r"/application/catalog-scan-jobs/[^/]+", path)
        ):
            return "catalog_poll"
        if (method == "POST" and path in {"/auth/login", "/auth/register"}) or (
            method == "GET" and path == "/auth/oidc/login"
        ):
            return "auth"
        if method == "POST" and any(
            candidate == mount or candidate.startswith(mount + "/")
            for candidate in (mount_path, path)
            for mount in (self.mcp_path, self.canonical_mcp_path)
        ):
            return "mcp"
        if (
            method == "GET"
            and (
                path
                in {
                    "/search",
                    "/public/search",
                    "/search/suggestions",
                    "/public/search/suggestions",
                }
                or path.startswith("/markdown/")
            )
        ) or (
            method == "POST"
            and (
                path == "/semantic-search"
                or path == "/data-management-maturity/assistant/messages"
                or path
                in {
                    "/business-terms/suggest-definition",
                    "/data-products/suggest-definition",
                }
                or re.fullmatch(
                    r"/glossaries/[^/]+/business-terms/ai-suggestions", path
                )
                or path == "/use-cases/validate-context"
                or path == "/data-issues/validate-context"
                or re.fullmatch(r"/data-issues/[^/]+/suggest-actions", path)
                or re.fullmatch(r"/use-cases/[^/]+/business-values/suggest", path)
                or re.fullmatch(r"/agent/conversations/[^/]+/messages", path)
                or re.fullmatch(r"/source-systems/[^/]+/(sync|connection/test)", path)
                or re.fullmatch(r"/admin/branding/assets/[^/]+", path)
                or re.fullmatch(
                    r"/(?:glossaries|collections|logical-data-models)/[^/]+/ai-mapping-analyses",
                    path,
                )
            )
        ):
            return "expensive"
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Match the same proxy-prefixed routes as the application without charging ordinary browsing.
        category = (
            self.category(get_route_path(scope), scope["method"])
            if scope["type"] == "http"
            else None
        )
        # Negotiated Markdown uses ordinary catalogue URLs but performs the same database work as document routes.
        if (
            category is None
            and scope["type"] == "http"
            and scope["method"] == "GET"
            and b"text/markdown" in dict(scope["headers"]).get(b"accept", b"").lower()
        ):
            category = "expensive"
        # Every HTTP request consumes the global budget; ordinary navigation keeps its separate allowance.
        if scope["type"] == "http":
            limiter = request_throttle()
            settings = limiter.settings
            request = Request(scope)
            # Trust only the ASGI peer; forwarded addresses require the server's trusted-proxy configuration.
            address = request.client.host if request.client else "unknown"
            maximum = (
                settings.auth_requests_per_minute
                if category == "auth"
                else settings.expensive_requests_per_minute
                if category in {"expensive", "catalog_submit"}
                else settings.requests_per_minute
            )
            limits = [("global", settings.global_requests_per_minute)]
            if category is not None:
                limits.append((f"{category}:ip:{address}", maximum))
            if category is not None and category != "auth":
                # Cookie-only APIs ignore Authorization, so that header must never replace their user budget.
                cookie = request.cookies.get(SESSION_COOKIE)
                claims = read_session_claims(cookie) if cookie else None
                authorization = (
                    request.headers.get("authorization") if category == "mcp" else None
                )
                if authorization is not None:
                    # MCP gives explicit credentials precedence; scheme casing cannot create a new budget.
                    scheme, separator, credential = authorization.partition(" ")
                    normalized = scheme.lower() + separator + credential
                    identity = (
                        "token:" + hashlib.sha256(normalized.encode()).hexdigest()
                    )
                else:
                    # Signed user IDs span addresses, conversations and renewed session cookies.
                    identity = f"user:{claims.user_id}" if claims else None
                if identity:
                    limits.append((f"{category}:{identity}", maximum))
            retry = limiter.admit(limits)
            if retry:
                await JSONResponse(
                    {"detail": "Too many requests. Please retry later."},
                    status_code=429,
                    headers={"Retry-After": str(retry), "Cache-Control": "no-store"},
                )(scope, receive, send)
                return
        await self.app(scope, receive, send)
