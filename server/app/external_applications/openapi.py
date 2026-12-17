"""Generate access documentation from registered boundaries and reviewed permissions."""

import json
from copy import deepcopy
from pathlib import Path

from fastapi import FastAPI
from fastapi.routing import APIRoute, iter_route_contexts

from app.authorization.human_access_metadata import (
    TERM_ETAG_WRITES,
    HumanOperationAccess,
)
from app.authorization.human_access_metadata import (
    access_conditions as human_access_conditions,
)
from app.authorization.human_access_metadata import (
    operation_access as human_operation_access,
)
from app.authorization.permission_reference import PERMISSION_REFERENCE
from app.external_applications.access_metadata import (
    CallerAccess,
    OperationAccess,
    access_description,
    caller_access,
    dependency_names,
)
from app.external_applications.permission_catalogue import (
    AVAILABLE_PERMISSIONS,
    PERMISSION_GROUPS,
)


def document_application_authorization_errors(entry: dict) -> None:
    # Application operations share bearer rejection and permission errors, including the per-source Manual API.
    for status, description in (
        ("401", "Missing, invalid, expired or inactive application credential"),
        (
            "403",
            "Application permission or permitted workflow requirement not satisfied",
        ),
    ):
        response = entry["responses"].setdefault(status, {"description": description})
        response.setdefault("content", {}).setdefault(
            "application/json",
            {"schema": {"$ref": "#/components/schemas/ApplicationAuthorizationError"}},
        )


def configure_application_openapi(app: FastAPI) -> None:
    # Presentation examples preserve published guide links but never determine operation eligibility.
    original = app.openapi
    examples = json.loads(
        Path(__file__).with_name("reference_examples.json").read_text()
    )

    def application_openapi():
        # FastAPI caches this document; enrich it once so repeated downloads remain stable.
        schema = original()
        if schema.get("x-access-metadata-version") == 1:
            return schema
        schema = deepcopy(schema)
        schema["x-application-permission-groups"] = [
            group.model_dump() for group in PERMISSION_GROUPS
        ]
        # Publish role scopes once; endpoint policies reference the same reviewed human reference definitions.
        schema["x-human-role-definitions"] = [
            role.model_dump() for role in PERMISSION_REFERENCE.roles
        ]
        schema["x-human-authorization-version"] = 1
        components = schema.setdefault("components", {})
        components.setdefault("schemas", {}).update(
            {
                "CallerAccess": CallerAccess.model_json_schema(
                    ref_template="#/components/schemas/{model}"
                ),
                "OperationAccess": OperationAccess.model_json_schema(
                    ref_template="#/components/schemas/{model}"
                ),
                "ApplicationAuthorizationError": {
                    "type": "object",
                    "required": ["detail"],
                    "properties": {
                        "detail": {
                            "oneOf": [
                                {"type": "string"},
                                {
                                    "type": "object",
                                    "required": ["code", "message"],
                                    "properties": {
                                        "code": {"type": "string"},
                                        "message": {"type": "string"},
                                    },
                                },
                            ]
                        }
                    },
                },
            }
        )
        components["schemas"]["OperationAccess"].pop("$defs", None)
        human_schema = HumanOperationAccess.model_json_schema(
            ref_template="#/components/schemas/{model}"
        )
        components["schemas"].update(human_schema.pop("$defs", {}))
        components["schemas"]["HumanOperationAccess"] = human_schema
        components.setdefault("securitySchemes", {}).update(
            {
                "applicationBearer": {
                    "type": "http",
                    "scheme": "bearer",
                    "description": "External application credentials; application permissions are listed per operation.",
                },
                "agentBearer": {
                    "type": "http",
                    "scheme": "bearer",
                    "description": "External agent credentials, independent of application and human identities.",
                },
                "browserSession": {
                    "type": "apiKey",
                    "in": "cookie",
                    "name": "marketplace_session",
                },
            }
        )
        reviewed = {}
        for group in PERMISSION_GROUPS:
            for permission in group.permissions:
                for operation in permission.operations:
                    key = (operation.method.lower(), operation.path)
                    if (
                        operation.path not in schema["paths"]
                        or key[0] not in schema["paths"][operation.path]
                    ):
                        raise RuntimeError(
                            f"Application permission references an unknown operation: {operation.method} {operation.path}"
                        )
                    reviewed.setdefault(key, []).append((group, permission))
        for context in iter_route_contexts(app.routes):
            if (
                not isinstance(context.original_route, APIRoute)
                or context.path is None
                or context.path not in schema["paths"]
            ):
                continue
            names = set(dependency_names(context.dependant))
            for method in context.methods or ():
                entry = schema["paths"][context.path].get(method.lower())
                if entry is None:
                    continue
                access = caller_access(names, context.path, method)
                # Authentication still comes from dependencies; documentation resolves exact service policy separately.
                human = next(
                    (
                        caller
                        for caller in access.alternatives
                        if caller.caller == "human"
                    ),
                    None,
                )
                if human is not None:
                    endpoint = context.original_route.endpoint
                    human_policy = human_operation_access(
                        endpoint.__module__, endpoint.__name__, method, context.path
                    )
                    human.conditions = [
                        *human_access_conditions(human_policy),
                        *(
                            condition
                            for condition in human.conditions
                            if not condition.startswith("Enabled browser-session User;")
                        ),
                    ]
                    human.domain_scope = human_policy.domain_scope
                    human.human_approval = human_policy.human_approval
                    # Preserve existing coarse permission labels for compatible consumers; the extension supplies exact alternatives.
                    entry["x-human-authorization"] = human_policy.model_dump()
                    if (
                        endpoint.__module__ == "app.business_terms.router"
                        and endpoint.__name__ in TERM_ETAG_WRITES
                    ):
                        # The HTTP parameter stays optional for the service's deliberate 428; its published contract is mandatory.
                        for parameter in entry.get("parameters", []):
                            if (
                                parameter["in"] == "header"
                                and parameter["name"].lower() == "if-match"
                            ):
                                parameter.update(
                                    required=True,
                                    schema={"type": "string"},
                                    description="Current Term ETag; missing returns 428, malformed returns 400 and stale returns 412.",
                                )
                        entry["responses"].update(
                            {
                                "400": {"description": "Malformed If-Match header"},
                                "412": {
                                    "description": "Term changed since the supplied ETag"
                                },
                                "428": {
                                    "description": "If-Match with the current Term ETag is required"
                                },
                            }
                        )
                grants = reviewed.get((method.lower(), context.path), [])
                application = next(
                    (
                        caller
                        for caller in access.alternatives
                        if caller.caller == "external_application"
                    ),
                    None,
                )
                if grants:
                    if application is None:
                        if (
                            "app.external_applications.authentication.get_publication_principal"
                            not in names
                        ):
                            raise RuntimeError(
                                f"Application catalogue conflicts with the caller boundary: {method} {context.path}"
                            )
                        application = CallerAccess(
                            caller="external_application",
                            domain_scope="The application's exact accountable Data Domain.",
                        )
                        access.alternatives.append(application)
                    required = {permission.code for _, permission in grants}
                    pending = list(required)
                    while pending:
                        for code in AVAILABLE_PERMISSIONS[pending.pop()].requires:
                            if code not in required:
                                required.add(code)
                                pending.append(code)
                    application.permissions = sorted(required)
                    # Product release reads use the same named grant for an Agent, without application prerequisites.
                    if method == "GET":
                        for caller in access.alternatives:
                            if caller.caller == "external_agent":
                                caller.permissions = sorted(
                                    {permission.code for _, permission in grants}
                                )
                    application.conditions = [
                        *application.conditions,
                        *(permission.description for _, permission in grants),
                    ]
                    entry["x-application-permissions"] = application.permissions
                    entry["x-application-scope"] = application.domain_scope
                # Per-source Manual maintenance is supported without a global application capability.
                if application is not None:
                    document_application_authorization_errors(entry)
                    if context.path.startswith("/application/lineage/edges"):
                        # Ownership fills only unassigned lineage scope; it never broadens ordinary Asset discovery.
                        application.domain_scope = "Both Assets must be in the application's exact Data Domain, or have no effective Data Domain and an unambiguous effective Data Owner on that domain's responsibility roster. Explicit foreign assignments are rejected. Only this application's own edges can be maintained."
                        application.conditions.append(
                            "Each endpoint accepts an Asset ID or an exact case-sensitive Qualified Name, independently. Both selectors must agree when supplied together; ambiguous names require source_system_id or asset_id. Existing human/provider edges cannot be adopted; retained provider observations prevent deletion. Generic Asset discovery and persisted graph reads retain their existing exact-domain visibility."
                        )
                        entry["x-application-scope"] = application.domain_scope
                    if (
                        not grants
                        and "app.assets.manual_router.maintenance_actor" not in names
                    ):
                        raise RuntimeError(
                            f"Application operation is missing reviewed permissions: {method} {context.path}"
                        )
                    group = grants[0][0] if grants else None
                    presentation = examples.get(f"{method} {context.path}", {})
                    entry["x-application-reference"] = {
                        "group": group.code if group else "manual-sources",
                        "group_title": group.label
                        if group
                        else "Manual Asset maintenance",
                        "id": presentation.get("id", entry["operationId"]),
                        **{
                            key: value
                            for key, value in presentation.items()
                            if key != "id"
                        },
                    }
                    if presentation:
                        entry["summary"] = presentation["title"]
                        entry["description"] = presentation["description"]
                entry["x-access"] = access.model_dump()
                entry["security"] = [
                    {}
                    if caller.caller == "anonymous"
                    else {
                        {
                            "human": "browserSession",
                            "external_agent": "agentBearer",
                            "external_application": "applicationBearer",
                        }[caller.caller]: []
                    }
                    for caller in access.alternatives
                ]
                entry["description"] = entry.get(
                    "description", ""
                ) + access_description(access)
        # Publish only a fully enriched document; failed coverage checks cannot leave a partial cache.
        schema["x-access-metadata-version"] = 1
        app.openapi_schema = schema
        return schema

    app.openapi = application_openapi
