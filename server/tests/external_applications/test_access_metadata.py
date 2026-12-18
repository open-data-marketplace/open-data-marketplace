"""Published access facts follow registered callers and never expand authentication."""

from copy import deepcopy

from fastapi.routing import APIRoute, iter_route_contexts

from app.external_applications.access_metadata import OperationAccess
from app.main import app


def test_every_http_operation_documents_callers_scope_and_workflow():
    # Full Swagger and downstream references share complete, validated access alternatives.
    schema = app.openapi()
    for route in iter_route_contexts(app.routes):
        if (
            not isinstance(route.original_route, APIRoute)
            or not route.original_route.include_in_schema
        ):
            continue
        for method in route.methods or ():
            operation = schema["paths"][route.path][method.lower()]
            access = OperationAccess.model_validate(operation["x-access"])
            assert access.alternatives
            assert all(caller.domain_scope for caller in access.alternatives)
            assert "### Access requirements" in operation["description"]
            assert len(operation["security"]) == len(access.alternatives)


def test_application_human_agent_and_public_boundaries_are_distinct():
    # Human administrative cookies cannot imply support for an application or Agent bearer.
    paths = app.openapi()["paths"]
    assert paths["/admin/external-applications"]["get"]["security"] == [
        {"browserSession": []}
    ]
    assert paths["/application/assets"]["get"]["security"] == [
        {"applicationBearer": []}
    ]
    assert paths["/auth/providers"]["get"]["security"] == [{}]
    shared = paths["/data-products/{product_id}/releases"]["get"]
    assert shared["security"] == [
        {"browserSession": []},
        {"agentBearer": []},
        {"applicationBearer": []},
    ]
    assert [caller["caller"] for caller in shared["x-access"]["alternatives"]] == [
        "human",
        "external_agent",
        "external_application",
    ]


def test_approval_and_source_grants_are_not_global_api_capabilities():
    # Staging an ownership proposal never performs the human decision; source grants remain separate.
    paths = app.openapi()["paths"]
    create = paths["/application/data-products"]["post"]["x-access"]["alternatives"][0]
    assert "data_product_create_publication_draft" in create["permissions"]
    assert "data_product_publish" not in create["permissions"]
    assert "acknowledge" in create["human_approval"][0]
    manual = paths["/manual-sources/{source_code}/assets"]["patch"]
    application = next(
        caller
        for caller in manual["x-access"]["alternatives"]
        if caller["caller"] == "external_application"
    )
    assert application["permissions"] == ["manual_asset_maintenance:{source_system_id}"]
    assert manual["x-application-reference"]["group"] == "manual-sources"
    assert not paths["/application/assets/{asset_id}/ownership"]["patch"]["x-access"][
        "alternatives"
    ][0]["human_approval"]


def test_repeated_openapi_generation_does_not_duplicate_access_text():
    # Downloads and Swagger requests must not progressively append duplicate access sections.
    first = deepcopy(app.openapi())
    assert app.openapi() == first
    assert (
        app.openapi()["paths"]["/application/assets"]["get"]["description"].count(
            "### Access requirements"
        )
        == 1
    )


def test_responsibility_people_keep_existing_custodian_contract_names_stable():
    # Data Domain responsibility rosters must not rename the established Application Domain custodian projection.
    schemas = app.openapi()["components"]["schemas"]
    assert set(schemas["ApplicationDomainPerson"]["properties"]) == {
        "id",
        "display_name",
        "email",
    }
    roster = schemas["ApplicationDomainResponsibilityPage"]["properties"]["items"]
    assert roster["items"]["$ref"] == (
        "#/components/schemas/ApplicationDomainResponsibilityPerson"
    )
    assert set(schemas["ApplicationDomainResponsibilityPerson"]["properties"]) == {
        "user_id",
        "display_name",
        "roles",
    }


def test_shared_product_operations_keep_agent_and_application_grants_independent():
    # Agent draft creation uses the existing publisher workflow; application staging has its narrower grant.
    paths = app.openapi()["paths"]
    access = paths["/data-product-publication-drafts"]["post"]["x-access"][
        "alternatives"
    ]
    agent = next(caller for caller in access if caller["caller"] == "external_agent")
    application = next(
        caller for caller in access if caller["caller"] == "external_application"
    )
    assert set(agent["permissions"]) == {
        "data_product_create_publication_draft",
        "data_product_publish",
        "data_product_publish.nominate_owner",
    }
    assert "data_product_publish" not in application["permissions"]
    reads = paths["/data-products/{product_id}/releases/{version}"]["get"]["x-access"][
        "alternatives"
    ]
    assert next(caller for caller in reads if caller["caller"] == "external_agent")[
        "permissions"
    ] == ["data_product_get_release"]


def test_manual_read_documents_no_human_application_grant_requirement():
    # Human source reads and custody-governed writes must not be conflated in the reference.
    paths = app.openapi()["paths"]
    readers = paths["/manual-sources/{source_code}/assets"]["get"]["x-access"][
        "alternatives"
    ]
    human = next(caller for caller in readers if caller["caller"] == "human")
    assert any(
        "without an application grant" in condition for condition in human["conditions"]
    )


def test_application_asset_detail_and_write_failure_contracts():
    # Keep absent Assets and failed saves distinguishable from authentication failures.
    schema = app.openapi()
    detail = "/application/assets/{asset_id}"
    for suffix, method in [
        ("", "get"),
        ("/description", "patch"),
        ("/ownership", "patch"),
    ]:
        operation = schema["paths"][detail + suffix][method]
        assert operation["security"] == [{"applicationBearer": []}]
        responses = operation["responses"]
        assert {"401", "403", "404"} <= responses.keys()
        assert ("409" in responses) == (method == "patch")
        for code in ("404", "409") if method == "patch" else ("404",):
            assert responses[code]["content"]["application/json"]["schema"] == {
                "$ref": "#/components/schemas/HttpErrorResponse"
            }
