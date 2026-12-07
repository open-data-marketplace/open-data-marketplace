"""MCP-only HTTP ingress policy, independent of tool and principal authorization."""

from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send

from app.mcp.config import checked_authority, checked_origin


class McpOriginProtection:
    def __init__(
        self,
        app: ASGIApp,
        *,
        mcp_path: str,
        allowed_hosts: tuple[str, ...],
        allowed_origins: tuple[str, ...],
    ) -> None:
        # Immutable operator configuration is the only authority; request Host/forwarded values grant nothing.
        self.app = app
        self.paths = (mcp_path.rstrip("/"), "/api" + mcp_path.rstrip("/"))
        self.allowed_hosts = frozenset(allowed_hosts)
        self.allowed_origins = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Check every HTTP method before FastMCP can inspect sessions, bodies or protocol messages.
        path = scope.get("path", "")
        root = scope.get("root_path", "").rstrip("/")
        if root and path.startswith(root + "/"):
            path = path[len(root) :]
        if scope["type"] == "http" and any(
            path == mount or path.startswith(mount + "/") for mount in self.paths
        ):
            headers = Headers(scope=scope)
            origins = headers.getlist("origin")
            try:
                valid_origin = not origins or (
                    len(origins) == 1
                    and checked_origin(origins[0]) in self.allowed_origins
                )
            except ValueError:
                valid_origin = False
            if not valid_origin:
                await Response("Forbidden Origin", status_code=403)(
                    scope, receive, send
                )
                return
            hosts = headers.getlist("host")
            try:
                valid_host = (
                    len(hosts) == 1
                    and checked_authority(hosts[0]) in self.allowed_hosts
                )
            except ValueError:
                valid_host = False
            if not valid_host:
                await Response("Misdirected Request", status_code=421)(
                    scope, receive, send
                )
                return
        await self.app(scope, receive, send)
