"""The application catalogue exposes only implemented, independently selectable authority."""

import pytest
from pydantic import ValidationError

from app.external_applications.permission_catalogue import (
    AVAILABLE_PERMISSIONS,
    PERMISSION_GROUPS,
)
from app.external_applications.schemas import ExternalApplicationConfiguration
from app.main import app


@pytest.mark.parametrize(
    "grants",
    [["unknown"], ["glossary_publish"], ["lineage_write"], ["data_product_publish"]],
)
def test_unknown_future_and_incomplete_permissions_are_rejected(grants):
    # Unimplemented APIs and missing prerequisites never become persisted authority.
    with pytest.raises(ValidationError):
        ExternalApplicationConfiguration(
            name="Finance", description="Reader", domain_id=1, api_permissions=grants
        )


def test_new_registrations_do_not_request_publication():
    # An administrator must deliberately choose each supported application operation.
    data = ExternalApplicationConfiguration(
        name="Finance", description="Reader", domain_id=1
    )
    assert data.api_permissions is None and data.scan_permissions == []
    assert ExternalApplicationConfiguration(
        name="Finance",
        description="Reader",
        domain_id=1,
        api_permissions=["asset_read"],
    ).api_permissions == ["asset_read"]


def test_quality_result_publication_moves_columns_without_changing_grants():
    # Presentation classifies the existing grant; it adds no prerequisites or new authority.
    code = "data_quality_result_publish"
    permission = AVAILABLE_PERMISSIONS[code]
    assert permission.action == "publish"
    assert permission.requires == []
    data = ExternalApplicationConfiguration(
        name="Quality publisher",
        description="Existing result publication only",
        domain_id=1,
        api_permissions=[code],
    )
    assert data.api_permissions == [code]
    schema = app.openapi()
    quality = next(
        group
        for group in schema["x-application-permission-groups"]
        if group["code"] == "quality"
    )
    published = next(p for p in quality["permissions"] if p["code"] == code)
    assert published["action"] == "publish"
    operation = schema["paths"]["/application/data-quality/checks/{check_id}/results"][
        "post"
    ]
    assert operation["x-access"]["alternatives"][0]["permissions"] == [code]


def test_issue_grants_are_separate_and_document_human_decisions():
    # Evidence and progress never silently acquire creation or approval authority.
    for grant in ("issue_create", "issue_evidence_write", "issue_workflow_write"):
        with pytest.raises(ValidationError):
            ExternalApplicationConfiguration(
                name="Issue integration",
                description="Issue integration",
                domain_id=1,
                api_permissions=[grant],
            )
        configured = ExternalApplicationConfiguration(
            name="Issue integration",
            description="Issue integration",
            domain_id=1,
            api_permissions=["issue_read", grant],
        )
        assert configured.api_permissions is not None
        assert set(configured.api_permissions) == {"issue_read", grant}
    paths = app.openapi()["paths"]
    for path, methods in paths.items():
        if not path.startswith("/application/issues"):
            continue
        for operation in methods.values():
            access = operation["x-access"]["alternatives"]
            assert len(access) == 1 and access[0]["caller"] == "external_application"
            assert "issue_read" in access[0]["permissions"]
            assert "before pagination" in " ".join(access[0]["conditions"])
            assert "human-only" in " ".join(access[0]["human_approval"])
            assert operation["security"] == [{"applicationBearer": []}]
    create = paths["/application/issues"]["post"]
    assert any(
        p["name"] == "Idempotency-Key" and p["required"] for p in create["parameters"]
    )
    assert (
        "data_domain_id"
        not in app.openapi()["components"]["schemas"]["ApplicationIssueCreate"][
            "properties"
        ]
    )
    assert "/application/issues/{issue_id}/close" not in paths
    assert "/application/issues/{issue_id}/assign" not in paths


def test_term_publication_is_separate_from_editing_and_has_no_human_approval():
    # Publication is deliberately grantable without editing, while draft reads remain an explicit prerequisite.
    grants = ["glossary_read", "business_term_read_draft", "glossary_publish"]
    data = ExternalApplicationConfiguration(
        name="Term publisher",
        description="Publication only",
        domain_id=1,
        api_permissions=grants,
    )
    assert data.api_permissions == sorted(grants)
    operation = app.openapi()["paths"][
        "/application/business-terms/{term_id}/working/publish"
    ]["post"]
    access = operation["x-access"]["alternatives"][0]
    assert set(access["permissions"]) == set(grants)
    assert access["human_approval"] == []
    assert {"412", "428", "409"} <= set(operation["responses"])
    assert "ETag" in operation["responses"]["200"]["headers"]
    concurrency = [
        parameter
        for parameter in operation["parameters"]
        if parameter["in"] == "header" and parameter["name"].lower() == "if-match"
    ]
    assert len(concurrency) == 1 and concurrency[0]["required"] is True
    response = app.openapi()["components"]["schemas"][
        "ApplicationPublishedTermWorkspace"
    ]
    assert response["properties"]["status"]["const"] == "published"
    assert response["properties"]["working_revision_id"]["type"] == "null"
    assert response["properties"]["published_revision_id"]["type"] == "integer"


def test_complete_deployed_catalogue_fits_the_registration_contract():
    # A growing reviewed catalogue must remain configurable without a separate hard-coded array limit.
    codes = sorted(AVAILABLE_PERMISSIONS)
    data = ExternalApplicationConfiguration(
        name="All APIs",
        description="Explicitly reviewed operations",
        domain_id=1,
        api_permissions=codes,
    )
    assert data.api_permissions == codes
    field = ExternalApplicationConfiguration.model_json_schema()["properties"][
        "api_permissions"
    ]
    assert field["anyOf"][0]["maxItems"] == len(codes)


def test_legacy_and_full_permission_updates_cannot_be_mixed():
    # There is one unambiguous grant selection per registration request.
    with pytest.raises(ValidationError):
        ExternalApplicationConfiguration(
            name="Finance",
            description="Reader",
            domain_id=1,
            api_permissions=[],
            scan_permissions=[],
        )


def test_openapi_uses_the_reviewed_permission_catalogue():
    # Every documented grant points to a real operation and unsupported actions have no HTTP contract.
    schema = app.openapi()
    assert schema["x-application-permission-groups"] == [
        group.model_dump() for group in PERMISSION_GROUPS
    ]
    assert len(AVAILABLE_PERMISSIONS) == len(set(AVAILABLE_PERMISSIONS))
    for group in PERMISSION_GROUPS:
        for permission in group.permissions:
            if not permission.available:
                assert not permission.operations
            for operation in permission.operations:
                entry = schema["paths"][operation.path][operation.method.lower()]
                assert permission.code in entry["x-application-permissions"]
    assert (
        schema["components"]["securitySchemes"]["applicationBearer"]["scheme"]
        == "bearer"
    )
