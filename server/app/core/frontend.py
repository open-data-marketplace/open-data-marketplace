from pathlib import Path

from fastapi import FastAPI
from starlette.responses import Response
from starlette.routing import Router
from starlette.staticfiles import StaticFiles
from starlette.types import Scope


class ClientBuild(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        # Revalidate builds so an updated deployment does not leave stale HTML.
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def mount_client(app: FastAPI, directory: Path | None) -> None:
    # Snapshot API routes before static mounting: unknown API URLs must stay 404s.
    # Reusing routes preserves their authorization and dependency overrides.
    app.mount("/api", Router(routes=list(app.routes)), name="api")
    if directory is not None:
        # Hash navigation returns to /; missing files must never return index.html.
        app.mount("/", ClientBuild(directory=directory, html=True), name="client")
