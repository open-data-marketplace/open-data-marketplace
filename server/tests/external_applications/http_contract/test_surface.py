"""Reconcile the tested surface with the registered application identity dependencies."""

from fastapi.routing import APIRoute, iter_route_contexts
from starlette.routing import Mount

from app.external_applications.access_metadata import dependency_names
from app.main import app
from tests.external_applications.http_contract import (
    test_assets,
    test_catalogue,
    test_issues,
    test_manual_assets,
    test_products,
    test_quality,
    test_scans,
)
from tests.external_applications.http_contract.support import status


def application_routes(routes):
    # Find the registered identity dependencies directly on the canonical or mounted routers.
    registered = {}
    for route in iter_route_contexts(routes):
        if not isinstance(route.original_route, APIRoute) or route.path is None:
            continue
        access = set(dependency_names(route.dependant))
        if any(
            name.startswith("app.external_applications.authentication.")
            for name in access
        ):
            for method in route.methods or ():
                registered[f"{method} {route.path}"] = route.original_route
    return registered


def test_every_registered_application_operation_has_an_http_workflow():
    # Reconcile the independent router inventory with the documented and exercised operations.
    registered = application_routes(app.routes)
    mount = next(
        route
        for route in app.routes
        if isinstance(route, Mount) and route.path == "/api"
    )
    assert application_routes(mount.routes) == registered
    documented = {
        f"{method.upper()} {path}"
        for path, operations in app.openapi()["paths"].items()
        for method, operation in operations.items()
        if "x-application-reference" in operation
    }
    declared = set()
    for module in (
        test_assets,
        test_catalogue,
        test_issues,
        test_manual_assets,
        test_products,
        test_quality,
        test_scans,
    ):
        assert not declared & module.OPERATIONS, (
            "Two workflows claim the same operation"
        )
        declared.update(module.OPERATIONS)
    assert declared == set(registered) == documented


def test_application_credentials_cannot_use_human_admin_or_internal_operations(
    http_api, api_owner
):
    # A configured application retains its own caller type regardless of its permission count.
    _, _, domain, _ = api_owner
    credentials = http_api.credentials["all"]
    for method, path, body in (
        ("GET", "/admin/external-applications", {}),
        ("GET", "/admin/external-agent-tokens", {}),
        (
            "PUT",
            f"/admin/external-applications/{credentials.application_id}",
            {
                "name": "Application",
                "description": "Configuration",
                "domain_id": domain.id,
                "api_permissions": [],
            },
        ),
        ("GET", "/data-products", {}),
        ("GET", "/data-use-contracts", {}),
        ("GET", "/use-cases", {}),
        ("GET", "/source-systems", {}),
        ("GET", f"/data-issues/{domain.id}", {}),
    ):
        response = http_api.request(
            method,
            path,
            token=credentials.token,
            **({"json": body} if method == "PUT" else {}),
        )
        assert response.status_code in {401, 403}, (method, path, response.status_code)
    listed = http_api.admin.get(
        f"/admin/external-applications/{credentials.application_id}"
    )
    status(listed, 200)
    if credentials.token in listed.text or "token_hash" in listed.text:
        raise AssertionError("Application inventory disclosed credential material")


def test_current_grants_and_rotation_apply_to_an_existing_client(http_api, api_owner):
    # Changes are enforced against the same issued bearer and rotation retires its previous secret.
    _, _, domain, _ = api_owner
    reader = http_api.credentials["asset_reader"]
    path = "/application/assets"
    original = http_api.request("GET", path, token=reader.token)
    status(original, 200)
    assert original.json()["domain_id"] == domain.id
    registration = f"/admin/external-applications/{reader.application_id}"
    configuration = {
        "name": "Lifecycle check",
        "description": "Recheck the current application grant",
        "domain_id": domain.id,
        "enabled": True,
        "api_permissions": [],
    }
    status(http_api.admin.put(registration, json=configuration), 200)
    status(http_api.request("GET", path, token=reader.token), 403)
    configuration["api_permissions"] = ["asset_read"]
    status(http_api.admin.put(registration, json=configuration), 200)
    status(http_api.request("GET", path, token=reader.token), 200)
    rotated = http_api.admin.post(f"{registration}/tokens/{reader.token_id}/rotate")
    status(rotated, 201)
    status(http_api.request("GET", path, token=reader.token), 401)
    current = http_api.request("GET", path, token=rotated.json()["token"])
    status(current, 200)
    assert current.json() == original.json()
