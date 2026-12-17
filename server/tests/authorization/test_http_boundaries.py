"""Keep every registered HTTP operation behind its declared entry boundary."""

from collections.abc import Callable, Iterator

from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts
from starlette.routing import BaseRoute, Mount

from app.authorization.authentication import get_current_principal
from app.business_values.suggestions import authenticated_suggestion_context
from app.core.dependencies import get_catalogue_reader, get_current_user
from app.data_management_maturity.router import (
    get_assistant_identity,
    get_maturity_reader,
)
from app.external_applications.authentication import (
    get_application_principal,
    get_publication_principal,
)
from app.main import app
from app.semantic_index.administration.router import admin_actor
from app.semantic_index.retrieval.factory import (
    authenticated_read_context,
    authenticated_streaming_context,
)

# Health, bootstrap and the sign-in flow must remain reachable before a session exists.
PRE_SESSION_OPERATIONS = {
    # Registry schemas are public documentation, like OpenAPI; this route executes no tools.
    ("GET", "/developer/mcp-reference"),
    ("GET", "/health"),
    ("GET", "/ready"),
    ("GET", "/config/public"),
    ("GET", "/branding/public"),
    ("GET", "/branding/assets/{identifier}"),
    ("GET", "/auth/providers"),
    ("GET", "/auth/session"),
    ("GET", "/auth/oidc/login"),
    ("GET", "/auth/oidc/callback"),
    ("POST", "/auth/register"),
    ("POST", "/auth/login"),
    ("POST", "/auth/logout"),
}
ENTRY_BOUNDARIES = {
    get_catalogue_reader,
    get_current_user,
    get_current_principal,
    get_application_principal,
    get_publication_principal,
    admin_actor,
    get_maturity_reader,
    get_assistant_identity,
    authenticated_read_context,
    authenticated_streaming_context,
    authenticated_suggestion_context,
}


def dependencies(node: Dependant) -> Iterator[Callable[..., object]]:
    # A route can inherit its boundary through a specialized context dependency.
    for dependency in node.dependencies:
        if dependency.call is not None:
            yield dependency.call
        yield from dependencies(dependency)


def operations(routes: list[BaseRoute]):
    # Flatten included routers so router-level dependencies count on their effective paths.
    return {
        (method, route.path): (route.endpoint, tuple(dependencies(route.dependant)))
        for route in iter_route_contexts(routes)
        if isinstance(route.original_route, APIRoute)
        for method in route.methods or ()
    }


def test_http_operations_have_an_entry_boundary() -> None:
    # Catalogue readers intentionally allow approved anonymous projections in public mode.
    pre_session = {
        operation
        for operation, (_, checks) in operations(app.routes).items()
        if ENTRY_BOUNDARIES.isdisjoint(checks)
    }
    assert pre_session == PRE_SESSION_OPERATIONS


def test_api_alias_uses_the_same_handlers_and_entry_boundaries() -> None:
    # Aliases must not drift into a second implementation with weaker dependencies.
    alias = next(
        route
        for route in app.routes
        if isinstance(route, Mount) and route.path == "/api"
    )
    assert operations(alias.routes) == operations(app.routes)
