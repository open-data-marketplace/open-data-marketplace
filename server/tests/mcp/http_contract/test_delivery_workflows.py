"""Verify publication, consumption and human review across the MCP/API boundary."""

import asyncio
import json
from copy import deepcopy
from datetime import date
from uuid import uuid4

import httpx
import yaml
from sqlalchemy import select

from app.data_issues.model import DataIssue
from app.data_products.model import DataProduct, DataProductRelease
from app.data_use_contracts.models.contract import DataUseContract
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from tests.duc_catalogue_fixtures import populate_products
from tests.external_applications.http_contract.conftest import register
from tests.external_applications.http_contract.support import status
from tests.external_applications.http_contract.test_products import (
    declaration,
    okf_declaration,
)
from tests.mcp.http_contract.results import Tools


def test_agent_publication_consumption_and_requester_isolation(
    marketplace, api_owner, api_database, record_property
):
    owner, _, domain, _ = api_owner
    with api_database.begin() as db:
        table, definition = declaration(db, owner, domain, "Agent publication contract")
        # ODCS resolves the same physical QN only when its authority matches the Source System code.
        db.get_one(SourceSystem, table.source_system_id).code = "publication"
    definition["id"] = str(uuid4())
    rest_reader = register(marketplace.admin, domain.id, {"data_product_get_release"})
    payload = "# Agent-reviewed declaration\n" + yaml.safe_dump(
        definition, sort_keys=False
    )

    async def verify():
        async with (
            marketplace.connect("all") as author,
            marketplace.connect("foreign") as other,
        ):
            tools = Tools(author, await author.list_tools(), record_property)
            draft = await tools.call(
                "data_product_create_publication_draft",
                declaration=payload,
                confirmed=True,
            )
            assert not draft["ownership_acknowledged"]
            response = marketplace.admin.post(
                f"/data-products/{draft['id']}/acknowledge-ownership",
                json={"motivation": "I accept Product ownership"},
            )
            status(response, 200)
            parameters = {"declaration": payload, "data_product_id": draft["id"]}
            validated = await tools.call(
                "data_product_validate_publication", **parameters
            )
            assert validated["valid"] and validated["ready_to_publish"]
            assert table.id in validated["exposed_asset_ids"]
            published = await tools.call(
                "data_product_publish", **parameters, confirmed=True
            )
            assert published["channel"] == "mcp" and published["version"] == "1.0.0"
            assert (
                published["actor_agent_id"]
                == marketplace.profiles["all"].application_id
            )
            assert (
                published["actor_application_id"] is None
                and published["actor_user_id"] is None
            )
            with api_database() as db:
                assert (
                    db.get_one(DataProduct, draft["id"]).current_published_version
                    == published["version"]
                )
                assert (
                    db.get_one(
                        DataProductRelease, published["id"]
                    ).original_submitted_yaml
                    == payload
                )
            patch = deepcopy(definition)
            patch["version"] = "1.0.1"
            patch["description"]["purpose"] = "Clarified account metadata purpose"
            update = {
                "declaration": patch,
                "data_product_id": draft["id"],
                "expected_current_version": "1.0.0",
            }
            checked = await tools.call("data_product_validate_publication", **update)
            assert checked["ready_to_publish"]
            following = await tools.call(
                "data_product_publish",
                **update,
                expected_revision=checked["expected_revision"],
                confirmed=True,
            )
            assert (
                following["version"] == "1.0.1" and following["id"] != published["id"]
            )
            immutable = await tools.call(
                "data_product_get_release", data_product_id=draft["id"], version="1.0.0"
            )
            assert immutable["declaration_yaml"] == published["declaration_yaml"]
            with httpx.Client(
                base_url=marketplace.url,
                trust_env=False,
                headers={"Authorization": f"Bearer {rest_reader.token}"},
            ) as rest:
                response = rest.get(f"/data-products/{draft['id']}/releases/1.0.0")
            status(response, 200)
            keys = ("id", "schema_sha256", "declaration_yaml")
            assert tuple(response.json()[key] for key in keys) == tuple(
                immutable[key] for key in keys
            )
            record_property("mcp_rest_parity", "data_product_get_release")
            case = await tools.call(
                "use_case_create",
                name="Account review",
                description="Review the published table",
                business_objective="Validate account metadata",
                type="offensive",
                use_case_owner_id=owner.id,
                domain_id=domain.id,
            )
            with api_database() as db:
                stored = db.get_one(UseCase, case["id"])
                assert (
                    stored.use_case_owner_id == owner.id
                    and stored.domain_id == domain.id
                )
            # Activity setup remains a human workflow, using the supported REST action.
            activity = marketplace.admin.post(
                f"/use-cases/{case['id']}/activities",
                json={
                    "name": "Inspect inputs",
                    "description": "Read the released table",
                },
            )
            status(activity, 201)
            activity_id = activity.json()["id"]
            request_key = str(uuid4())
            preview = await tools.call(
                "data_product_execute_access_request",
                request_key=request_key,
                action="prepare",
                information={
                    "use_case_activity_id": activity_id,
                    "data_product_ids": [draft["id"]],
                    "purpose": "Inspect account metadata",
                    "justification": "Review the released catalogue contract",
                    "start_date": date.today().isoformat(),
                },
            )
            assert (
                preview["state"] == "review_required"
                and not preview["access_provisioned"]
            )
            submit = await tools.call(
                "data_product_execute_access_request",
                request_key=request_key,
                action="submit",
                confirmed=True,
            )
            assert submit["state"] == "submitted" and not submit["access_provisioned"]
            assert (
                await tools.call(
                    "data_product_execute_access_request",
                    request_key=request_key,
                    action="submit",
                    confirmed=True,
                )
            )["contract_id"] == submit["contract_id"]
            denied = await other.call_tool_mcp(
                "data_product_execute_access_request",
                {
                    "input": {
                        "request_key": request_key,
                        "action": "submit",
                        "confirmed": True,
                    }
                },
            )
            assert denied.is_error
            status_page = await tools.call("data_product_list_access_requests")
            assert status_page["total"] == 1 and status_page["items"]
            with api_database() as db:
                contract = db.get_one(DataUseContract, submit["contract_id"])
                assert contract.use_case_activity_id == activity_id
                assert (
                    contract.requested_by_agent_id
                    == marketplace.profiles["all"].application_id
                )
                assert f"DUC-{contract.id:04d}" == submit["reference"]

    asyncio.run(verify())


def test_legacy_issue_intake_comment_and_human_discovery(
    marketplace, api_owner, api_database, record_property
):
    _, _, domain, _ = api_owner

    async def verify():
        async with (
            marketplace.connect("all") as steward,
            marketplace.connect(human=True) as human,
        ):
            tools = Tools(steward, await steward.list_tools(), record_property)
            visible = Tools(human, await human.list_tools(), record_property)
            title = "Accounts reconciliation exception"
            reported = await tools.call(
                "data_issue_create",
                title=title,
                description="A control did not balance",
                data_domain_id=domain.id,
                subjects=[
                    {
                        "subject_type": "data_domain",
                        "subject_id": domain.id,
                        "role": "PRIMARY",
                    }
                ],
                request_key=str(uuid4()),
                confirmed=True,
            )
            issue_id = reported["data_issue_id"]
            comment = await tools.call(
                "data_issue_add_comment",
                data_issue_id=issue_id,
                body="Reviewed the control",
                request_key=str(uuid4()),
                confirmed=True,
            )
            assert comment["data_issue_id"] == issue_id
            assert (await visible.call("data_issue_get", data_issue_id=issue_id))[
                "issue"
            ]["id"] == issue_id
            search = await visible.call("data_issue_search")
            assert {item["id"] for item in search["items"]} == {issue_id}
            # The offline fixture exercises the documented unavailable response through the human session.
            similar = await human.call_tool_mcp(
                "data_issue_find_similar", {"input": {"description": title}}
            )
            assert similar.is_error
            problem = json.loads(similar.content[0].text)
            assert problem["code"] == "unavailable" and problem["retryable"]
            record_property("mcp_unavailable", "data_issue_find_similar")
            for operation in (
                "data_issue_get",
                "data_issue_search",
                "data_issue_find_similar",
            ):
                invalid = await human.call_tool_mcp(
                    operation, {"input": "fixture-marker"}
                )
                assert (
                    invalid.is_error
                    and json.loads(invalid.content[0].text)["code"] == "invalid_input"
                )
                record_property("mcp_access", operation)
            with api_database() as db:
                assert (
                    db.scalars(select(DataIssue).where(DataIssue.id == issue_id))
                    .one()
                    .title
                    == title
                )

    asyncio.run(verify())


def test_okf_bundle_publication_and_discovery(
    marketplace, api_owner, api_database, record_property
):
    # A real retained OKF volume exposes its bundle metadata through the published declaration.
    owner, _, domain, _ = api_owner
    volume, files, document, element = okf_declaration(api_database, owner, domain)
    with api_database.begin() as db:
        structured = DataProduct(
            name="Account input",
            definition="Controlled table for the combined request",
            type="subject-oriented",
            update_frequency="daily",
            domain_id=domain.id,
            data_product_owner_id=owner.id,
            certification_status=False,
        )
        db.add(structured)
        db.flush()
        structured_tables = {
            table.id for table in populate_products(db, [structured]).tables
        }
    document["id"] = str(uuid4())
    declaration_yaml = yaml.safe_dump(document, sort_keys=False)

    async def verify():
        async with marketplace.connect("all") as author:
            tools = Tools(author, await author.list_tools(), record_property)
            draft = await tools.call(
                "data_product_create_publication_draft",
                declaration=declaration_yaml,
                confirmed=True,
            )
            status(
                marketplace.admin.post(
                    f"/data-products/{draft['id']}/acknowledge-ownership",
                    json={
                        "motivation": "I accept responsibility for the knowledge bundle"
                    },
                ),
                200,
            )
            arguments = {
                "declaration": declaration_yaml,
                "data_product_id": draft["id"],
            }
            reviewed = await tools.call(
                "data_product_validate_publication", **arguments
            )
            assert (
                reviewed["ready_to_publish"]
                and volume.id in reviewed["exposed_asset_ids"]
            )
            release = await tools.call(
                "data_product_publish", **arguments, confirmed=True
            )
            stored = await tools.call(
                "data_product_get_release",
                data_product_id=draft["id"],
                version=release["version"],
            )
            assert yaml.safe_load(stored["declaration_yaml"])["outputPorts"][0][
                "customProperties"
            ][0]["value"]["elements"] == [element]
            product = await tools.call(
                "data_product_get",
                data_product_id=draft["id"],
                include_data_assets=True,
            )
            assert {asset["id"] for asset in product["linked_data_assets"]} == {
                volume.id
            }
            table_product = await tools.call(
                "data_product_get",
                data_product_id=structured.id,
                include_data_assets=True,
            )
            assert structured_tables <= {
                asset["id"] for asset in table_product["linked_data_assets"]
            }
            case = await tools.call(
                "use_case_create",
                name="Dependency research",
                description="Review the knowledge bundle",
                business_objective="Understand model dependencies",
                type="offensive",
                use_case_owner_id=owner.id,
                domain_id=domain.id,
            )
            activity = marketplace.admin.post(
                f"/use-cases/{case['id']}/activities",
                json={
                    "name": "Inspect bundle",
                    "description": "Review the OKF entry point",
                },
            )
            status(activity, 201)
            request_key = str(uuid4())
            preview = await tools.call(
                "data_product_execute_access_request",
                request_key=request_key,
                information={
                    "use_case_activity_id": activity.json()["id"],
                    "data_product_ids": [draft["id"], structured.id],
                    "purpose": "Inspect documented dependencies",
                    "justification": "Review affected knowledge entries",
                    "start_date": date.today().isoformat(),
                },
            )
            assert (
                preview["scope_preview"]["bundles"]
                and preview["scope_preview"]["bindings"]
                and not preview["access_provisioned"]
            )
            confirmed = await tools.call(
                "data_product_execute_access_request",
                request_key=request_key,
                action="submit",
                confirmed=True,
            )
            assert confirmed["contract_id"] and not confirmed["access_provisioned"]
            with api_database() as db:
                contract = db.get_one(DataUseContract, confirmed["contract_id"])
                assert {item.data_product_id for item in contract.data_products} == {
                    draft["id"],
                    structured.id,
                }
                assert (
                    db.get_one(DataProduct, draft["id"]).data_format == "unstructured"
                )
                assert {file.name for file in files} == {
                    element["entry_point"],
                    element["validation_evidence"],
                }

    asyncio.run(verify())
