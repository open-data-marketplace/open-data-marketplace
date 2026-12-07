"""Real MySQL revision API, catalogue validation and copied-owner authorization tests."""

from collections.abc import Generator
from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.audit.model import AuditRecord
from app.classifications.model import ClassificationAssignment
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.data_products.model import DataProductAsset
from app.data_use_contracts.models import DataUseContractRevision
from app.data_use_contracts.odcs_validation import get_odcs_validator
from app.data_use_contracts.policies import AccessPolicies
from app.data_use_contracts.revision_runtime import (
    ApprovedMaskingPolicy,
    RevisionRuntime,
    get_revision_runtime,
)
from app.data_use_contracts.revision_schemas import (
    ColumnPolicy,
    DraftRevisionRequest,
    RowFilterPolicy,
)
from app.data_use_contracts.revision_service import RevisionService
from app.main import app
from app.source_systems.model import SourceSystem
from app.users.model import User
from tests.data_use_contracts import test_data_use_contracts_mysql as legacy
from tests.data_use_contracts.test_data_use_contracts_mysql import World

world = legacy.world
pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


class PrefixParameters(BaseModel):
    # This test registry approves bounded data parameters; SQL is never a mask parameter.
    model_config = ConfigDict(extra="forbid")
    visible_prefix: int = Field(default=2, ge=0, le=4)


@dataclass
class RevisionWorld:
    world: World
    tables: list[Asset]
    columns: list[list[Asset]]
    runtime: RevisionRuntime
    initial: DraftRevisionRequest


def catalogue(world: World) -> RevisionWorld:
    # Build the real Product mapping and typed contains edges used by policy and binding validation.
    db = world.db
    key = uuid4().hex
    source = SourceSystem(
        code=f"duc-{key}",
        name=f"DUC source {key}",
        source_type="mysql",
        data_domain_id=world.case.domain_id,
    )
    db.add(source)
    db.flush()
    table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
    column_type = db.scalar(select(AssetType).where(AssetType.code == "column"))
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    assert table_type and column_type and contains
    tables, all_columns, bindings, objects, policies = [], [], [], [], []
    for index, product in enumerate(world.products):
        table = Asset(
            name=f"orders_{index}",
            asset_type=table_type,
            source_system_id=source.id,
            external_qualified_name=f"mysql://{source.code}/db/orders_{index}",
        )
        db.add(table)
        db.flush()
        columns = [
            Asset(
                name=name,
                asset_type=column_type,
                source_system_id=source.id,
                external_qualified_name=f"{table.external_qualified_name}/{name}",
            )
            for name in ("country`code", "amount")
        ]
        db.add_all(columns)
        db.flush()
        db.add(DataProductAsset(asset_id=table.id, data_product_id=product.id))
        db.add_all(
            AssetRelationship(
                source_asset_id=table.id,
                target_asset_id=column.id,
                relationship_type_id=contains.id,
            )
            for column in columns
        )
        bindings.append(
            {
                "data_product_id": product.id,
                "table_asset_id": table.id,
                "odcs_object_id": f"table{table.id}",
                "canonical_location": table.external_qualified_name,
                "classification_code": "UNCLASSIFIED",
                "columns": [
                    {
                        "column_asset_id": column.id,
                        "odcs_property_id": f"column{column.id}",
                        "canonical_location": column.external_qualified_name,
                        "classification_code": "UNCLASSIFIED",
                    }
                    for column in columns
                ],
            }
        )
        objects.append(
            {
                "id": f"table{table.id}",
                "name": table.name,
                "physicalName": table.name,
                "logicalType": "object",
                "physicalType": "table",
                "properties": [
                    {
                        "id": f"column{column.id}",
                        "name": column.name,
                        "physicalName": column.name,
                        "logicalType": "string" if position == 0 else "integer",
                        "physicalType": "VARCHAR(8)" if position == 0 else "INT",
                    }
                    for position, column in enumerate(columns)
                ],
            }
        )
        policies.extend(
            {
                "data_product_id": product.id,
                "table_asset_id": table.id,
                "column_asset_id": column.id,
                "action": "include",
                "reason": "Requested projection",
            }
            for column in columns
        )
        tables.append(table)
        all_columns.append(columns)
    db.flush()
    initial = DraftRevisionRequest.model_validate(
        {
            "expected_revision_id": None,
            "idempotency_key": str(uuid4()),
            "odcs_api_version": "v3.1.0",
            "odcs_document": {
                "apiVersion": "v3.1.0",
                "kind": "DataContract",
                "id": f"DUC-{world.contract.id}",
                "version": "1",
                "status": "draft",
                "schema": objects,
            },
            "bindings": bindings,
            "policies": {
                "target": "mysql",
                "columns": policies,
                "row_filters": [],
                "shared_conditions": [],
                "product_conditions": [
                    {"data_product_id": product.id, "conditions": []}
                    for product in world.products
                ],
            },
            "change_summary": "Capture original consumer request",
        }
    )
    runtime = RevisionRuntime(
        validator=get_odcs_validator(),
        masks={
            ("prefix", "1"): ApprovedMaskingPolicy(
                parameters=PrefixParameters, output_type="string"
            )
        },
    )
    return RevisionWorld(world, tables, all_columns, runtime, initial)


@pytest.fixture
def revision_world(world: World) -> RevisionWorld:
    # The inherited outer transaction rolls all regular API history back after each test.
    return catalogue(world)


@pytest.fixture
def api(revision_world: RevisionWorld) -> Generator[TestClient, None, None]:
    # Existing authentication and runtime providers are restored even when an API assertion fails.
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: revision_world.world.db
    app.dependency_overrides[get_current_user] = lambda: revision_world.world.requester
    app.dependency_overrides[get_revision_runtime] = lambda: revision_world.runtime
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def url(rw: RevisionWorld) -> str:
    # All revision resources remain scoped to the same existing DUC route.
    return f"/data-use-contracts/{rw.world.contract.id}"


def set_actor(actor: User) -> None:
    # Authentication is isolated here; the real service still checks identity and copied assignment.
    app.dependency_overrides[get_current_user] = lambda: actor


def first(api: TestClient, rw: RevisionWorld) -> int:
    # Initial consumer intent is supplied explicitly, never generated from the catalogue.
    response = api.post(
        url(rw) + "/revisions/drafts", json=rw.initial.model_dump(mode="json")
    )
    assert response.status_code == 201, response.text
    assert response.json()["revision_status"] == "draft"
    return response.json()["id"]


def owner_draft(
    rw: RevisionWorld, expected: int, *, action: str = "exclude"
) -> DraftRevisionRequest:
    # Copy the whole snapshot but change only the first owner's assigned column policy.
    proposal = rw.initial.model_copy(deep=True)
    proposal.expected_revision_id = expected
    # Server-managed labels come from the reviewed revision, not a hard-coded original request.
    current = rw.world.db.get(DataUseContractRevision, expected)
    assert current is not None
    for field in ("version", "status"):
        proposal.odcs_document[field] = current.odcs_document[field]
    proposal.idempotency_key = uuid4()
    proposal.change_summary = "Restrict owner scope"
    values = proposal.policies.columns[0].model_dump(mode="json")
    values.update(action=action, reason="Protect the requested use")
    if action == "mask":
        values.update(
            masking_policy_id="prefix",
            masking_policy_version="1",
            parameters={},
            expected_output_type="string",
        )
    proposal.policies.columns[0] = ColumnPolicy.model_validate(values)
    return proposal


def test_historical_contract_and_revision_retrieval(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # Old DUCs remain readable with empty revision history and no synthetic effective document.
    rw = revision_world
    assert api.get(url(rw)).status_code == 200
    assert api.get(url(rw) + "/revisions").json()["total"] == 0
    for resource in ("/revisions/current", "/revisions/effective", "/odcs"):
        assert api.get(url(rw) + resource).status_code == 404
    identity = first(api, rw)
    page = api.get(url(rw) + "/revisions?limit=1").json()
    assert (
        page["total"] == 1
        and page["items"][0]["author"]["user_id"] == rw.world.requester.id
    )
    current = api.get(url(rw) + "/revisions/current?include_document=true").json()
    assert (
        current["id"] == identity
        and current["is_current"]
        and not current["is_effective"]
    )
    assert (
        current["validation_status"] == "valid"
        and current["parent_revision_id"] is None
    )
    assert current["bindings"] == rw.initial.model_dump(mode="json")["bindings"]
    assert (
        api.get(url(rw) + f"/revisions/{identity}/odcs").json()
        == rw.initial.odcs_document
    )
    assert api.get(url(rw) + "/odcs").json() == rw.initial.odcs_document
    assert api.get(url(rw) + f"/revisions/{identity}").status_code == 200
    assert api.get(url(rw) + "/revisions/effective").status_code == 404
    assert api.get("/api" + url(rw) + "/revisions/current").status_code == 200


def test_validation_is_read_only_and_official_errors_are_distinct(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # Official failures identify constraints without echoing sensitive instance values or creating rows.
    rw = revision_world
    db = rw.world.db
    audit_before = db.scalar(select(func.count()).select_from(AuditRecord))
    data = rw.initial.model_dump(mode="json", exclude={"idempotency_key"})
    response = api.post(url(rw) + "/revisions/validate", json=data)
    assert response.status_code == 200, response.text
    assert (
        response.json()["official_status"]
        == response.json()["marketplace_status"]
        == "valid"
    )
    assert response.json()["schema_sha256"]
    assert db.scalar(select(func.count()).select_from(DataUseContractRevision)) == 0
    assert db.scalar(select(func.count()).select_from(AuditRecord)) == audit_before
    data["odcs_document"]["api_version"] = "invalid-sensitive-value"
    response = api.post(url(rw) + "/revisions/validate", json=data)
    assert response.status_code == 422
    assert response.json()["detail"][0]["layer"] == "official"
    assert "invalid-sensitive-value" not in response.text
    app.dependency_overrides[get_revision_runtime] = lambda: RevisionRuntime(
        validator=None
    )
    response = api.post(
        url(rw) + "/revisions/drafts", json=rw.initial.model_dump(mode="json")
    )
    assert response.status_code == 503
    assert db.scalar(select(func.count()).select_from(DataUseContractRevision)) == 0


def test_saved_documents_remain_readable_without_validator_provider(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # Reading immutable evidence must remain possible even if the write-time schema provider is unavailable.
    rw = revision_world
    identity = first(api, rw)

    def unavailable() -> RevisionRuntime:
        # A broken provider makes accidental validation dependencies visible on read endpoints.
        raise HTTPException(503, "Official ODCS validation unavailable")

    app.dependency_overrides[get_revision_runtime] = unavailable
    for resource in ("/odcs", f"/revisions/{identity}/odcs"):
        response = api.get(url(rw) + resource)
        assert response.status_code == 200, response.text
        assert response.json() == rw.initial.odcs_document


def test_copied_owner_authority_cross_product_and_disabled_actor(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # Reassigning today's Product owner never transfers this contract's snapshotted approval scope.
    rw = revision_world
    initial = first(api, rw)
    rw.world.products[0].data_product_owner_id = rw.world.requester.id
    rw.world.db.flush()
    proposal = owner_draft(rw, initial)
    assert (
        api.post(
            url(rw) + "/revisions/drafts", json=proposal.model_dump(mode="json")
        ).status_code
        == 403
    )
    set_actor(rw.world.owner)
    cross_product = proposal.model_copy(deep=True)
    cross_product.policies.columns[-1].action = "exclude"
    assert (
        api.post(
            url(rw) + "/revisions/drafts", json=cross_product.model_dump(mode="json")
        ).status_code
        == 403
    )
    response = api.post(
        url(rw) + "/revisions/drafts", json=proposal.model_dump(mode="json")
    )
    assert response.status_code == 201, response.text
    rw.world.owner.is_disabled = True
    assert api.get(url(rw) + "/revisions").status_code == 403


def test_idempotency_stale_mutation_comparison_and_original_request(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # Identical retries converge on one immutable event, while stale or conflicting bodies never overwrite history.
    rw = revision_world
    initial = first(api, rw)
    set_actor(rw.world.owner)
    proposal = owner_draft(rw, initial)
    body = proposal.model_dump(mode="json")
    response = api.post(url(rw) + "/revisions/drafts", json=body)
    assert response.status_code == 201, response.text
    second = response.json()["id"]
    retry = api.post(url(rw) + "/revisions/drafts", json=body)
    assert retry.status_code == 200 and retry.json()["id"] == second
    changed_key_body = proposal.model_copy(deep=True)
    changed_key_body.change_summary = "Reused key for a different intent"
    assert (
        api.post(
            url(rw) + "/revisions/drafts", json=changed_key_body.model_dump(mode="json")
        ).status_code
        == 409
    )
    stale = owner_draft(rw, initial)
    assert (
        api.post(
            url(rw) + "/revisions/drafts", json=stale.model_dump(mode="json")
        ).status_code
        == 409
    )
    no_change = proposal.model_copy(deep=True)
    no_change.expected_revision_id = second
    no_change.odcs_document.update(
        {key: response.json()["odcs_document"][key] for key in ("version", "status")}
    )
    no_change.idempotency_key = uuid4()
    assert (
        api.post(
            url(rw) + "/revisions/drafts", json=no_change.model_dump(mode="json")
        ).json()["id"]
        == second
    )
    assert (
        rw.world.db.scalar(select(func.count()).select_from(DataUseContractRevision))
        == 2
    )
    diff = api.get(
        url(rw)
        + f"/revisions/compare?from_revision_id={initial}&to_revision_id={second}"
    ).json()
    assert diff["complete"] and len(diff["products"]) == 1
    assert diff["products"][0]["data_product_id"] == rw.world.products[0].id
    change = diff["products"][0]["tables"][0]["columns"][0]["changes"][0]
    assert change["change_type"] == "include_to_exclude"
    assert change["actor"]["user_id"] == rw.world.owner.id
    assert (
        api.get(url(rw) + f"/revisions/{initial}/odcs").json()
        == rw.initial.odcs_document
    )
    assert (
        rw.world.contract.status == "proposed"
        and rw.world.contract.effective_revision_id is None
    )
    assert all(
        approval.approval_status == "pending"
        for approval in rw.world.contract.data_products
    )


def test_mask_parameters_are_approved_normalized_and_persisted(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # Only trusted versioned policy definitions can normalize parameters or declare a changed output type.
    rw = revision_world
    initial = first(api, rw)
    set_actor(rw.world.owner)
    proposal = owner_draft(rw, initial, action="mask")
    for field, value in (
        ("masking_policy_id", "unknown"),
        ("masking_policy_version", "999"),
        ("expected_output_type", "binary"),
        ("parameters", {"sql": "SHA2(secret, 256)"}),
    ):
        bad = proposal.model_copy(deep=True)
        setattr(bad.policies.columns[0], field, value)
        response = api.post(
            url(rw) + "/revisions/drafts", json=bad.model_dump(mode="json")
        )
        assert response.status_code == 422, response.text
    response = api.post(
        url(rw) + "/revisions/drafts", json=proposal.model_dump(mode="json")
    )
    assert response.status_code == 201, response.text
    assert response.json()["policies"]["columns"][0]["parameters"] == {
        "visible_prefix": 2
    }
    assert proposal.policies.columns[0].parameters == {}
    saved = rw.world.db.get(DataUseContractRevision, response.json()["id"])
    assert saved is not None
    persisted = AccessPolicies.model_validate(saved.addendums)
    mask = persisted.products[0].tables[0].columns[0].mask
    assert mask is not None and mask.parameters == {"visible_prefix": 2}
    assert (
        api.post(
            url(rw) + "/revisions/drafts", json=proposal.model_dump(mode="json")
        ).status_code
        == 200
    )


def test_filter_preview_uses_catalogue_identifiers_and_bound_values(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # Literal fragments stay parameter data and embedded backticks are escaped in display identifiers.
    rw = revision_world
    initial = first(api, rw)
    set_actor(rw.world.owner)
    proposal = owner_draft(rw, initial)
    injected = "NL'); DROP TABLE users; --"
    row = RowFilterPolicy.model_validate(
        {
            "filter_id": str(uuid4()),
            "data_product_id": rw.world.products[0].id,
            "table_asset_id": rw.tables[0].id,
            "predicate": {
                "op": "and",
                "arguments": [
                    {
                        "op": "eq",
                        "column_asset_id": rw.columns[0][0].id,
                        "parameter": "country",
                    },
                    {
                        "op": "gte",
                        "column_asset_id": rw.columns[0][1].id,
                        "parameter": "minimum",
                    },
                ],
            },
            "referenced_column_asset_ids": [c.id for c in rw.columns[0]],
            "parameters": {"country": injected, "minimum": 10},
            "reason": "Limit reviewed population",
        }
    )
    proposal.policies.row_filters.append(row)
    response = api.post(
        url(rw) + "/access-policies/validate",
        json={
            "expected_revision_id": initial,
            "policies": proposal.policies.model_dump(mode="json"),
        },
    )
    assert response.status_code == 200, response.text
    preview = response.json()["previews"][0]
    assert (
        preview["where_preview"] == "WHERE (`country``code` = :p0 AND `amount` >= :p1)"
    )
    assert injected not in preview["where_preview"]
    assert preview["parameters"] == {"p0": injected, "p1": 10}
    assert response.json()["official_status"] == "not_run"
    assert (
        rw.world.db.scalar(select(func.count()).select_from(DataUseContractRevision))
        == 1
    )
    saved = api.post(
        url(rw) + "/revisions/drafts", json=proposal.model_dump(mode="json")
    )
    assert saved.status_code == 201, saved.text
    row_state = rw.world.db.get(DataUseContractRevision, saved.json()["id"])
    assert row_state is not None
    persisted = AccessPolicies.model_validate(row_state.addendums)
    expression = persisted.products[0].tables[0].row_filters[0].expression
    assert expression is not None and expression.op == "and"


def test_invalid_column_location_and_classification_return_actionable_errors(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # Membership, canonical path and inherited confidentiality are validated independently of official syntax.
    rw = revision_world
    initial = first(api, rw)
    set_actor(rw.world.owner)
    proposal = owner_draft(rw, initial)
    bad = proposal.model_copy(deep=True)
    bad.policies.columns[0].column_asset_id = 2147483647
    result = api.post(
        url(rw) + "/access-policies/validate",
        json={
            "expected_revision_id": initial,
            "policies": bad.policies.model_dump(mode="json"),
        },
    )
    assert (
        result.status_code == 422
        and result.json()["detail"][0]["code"] == "POLICY_BINDING"
    )
    bad = proposal.model_copy(deep=True)
    bad.bindings[0].columns[0].column_asset_id = rw.columns[1][0].id
    assert (
        api.post(
            url(rw) + "/revisions/validate",
            json=bad.model_dump(mode="json", exclude={"idempotency_key"}),
        ).status_code
        == 422
    )
    bad = proposal.model_copy(deep=True)
    bad.bindings[0].canonical_location = "mysql://wrong/db/table"
    result = api.post(
        url(rw) + "/revisions/validate",
        json=bad.model_dump(mode="json", exclude={"idempotency_key"}),
    )
    assert (
        result.status_code == 422
        and result.json()["detail"][0]["code"] == "CANONICAL_LOCATION"
    )
    rw.world.db.add(
        ClassificationAssignment(
            classification_id=3,
            target_type="DATA_ASSET",
            target_id=rw.columns[0][0].id,
            created_by=rw.world.requester.id,
        )
    )
    rw.world.db.flush()
    result = api.post(
        url(rw) + "/revisions/validate",
        json=proposal.model_dump(mode="json", exclude={"idempotency_key"}),
    )
    assert (
        result.status_code == 422
        and result.json()["detail"][0]["code"] == "CLASSIFICATION"
    )
    proposal.bindings[0].columns[0].classification_code = "CONFIDENTIAL"
    result = api.post(
        url(rw) + "/revisions/drafts", json=proposal.model_dump(mode="json")
    )
    assert result.status_code == 201, result.text


def test_known_native_types_and_unconfirmed_revision_decisions_fail_closed(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # ODCS types cannot override catalogue metadata, and revision decisions require explicit confirmation.
    rw = revision_world
    initial = first(api, rw)
    set_actor(rw.world.owner)
    native = rw.world.db.scalar(
        select(AssetAttributeType).where(
            AssetAttributeType.asset_type_id == rw.columns[0][1].asset_type_id,
            AssetAttributeType.code == "native_type",
        )
    )
    assert native is not None
    rw.world.db.add(
        AssetAttributeValue(
            asset_id=rw.columns[0][1].id,
            attribute_type_id=native.id,
            asset_type_id=native.asset_type_id,
            data_type="text",
            value_text="INT",
        )
    )
    rw.world.db.flush()
    proposal = owner_draft(rw, initial)
    obj = proposal.odcs_document["schema"]
    assert isinstance(obj, list) and isinstance(obj[0], dict)
    properties = obj[0]["properties"]
    assert isinstance(properties, list) and isinstance(properties[1], dict)
    properties[1]["physicalType"] = "BIGINT"
    result = api.post(
        url(rw) + "/revisions/validate",
        json=proposal.model_dump(mode="json", exclude={"idempotency_key"}),
    )
    assert (
        result.status_code == 422
        and result.json()["detail"][0]["code"] == "PHYSICAL_TYPE"
    )
    result = api.post(
        url(rw) + f"/data-products/{rw.world.products[0].id}/approve",
        json={"approval_comment": "Legacy approval"},
    )
    assert result.status_code == 422, result.text
    assert api.get(url(rw) + "/revisions/effective").status_code == 404
    assert rw.world.contract.current_revision_id == initial
    assert all(
        row.decision_revision_id is None for row in rw.world.contract.data_products
    )


def test_revision_visibility_matches_existing_catalogue_without_new_mutation_authority(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # Catalogue reads do not grant Guest write access; explicit administrator addendums retain attribution.
    rw = revision_world
    identity = first(api, rw)
    outsider = User(
        username=f"outsider-{uuid4().hex}", password="unused", email="", role="guest"
    )
    rw.world.db.add(outsider)
    # Preserve the authenticated identity across the rejected write’s rollback.
    rw.world.db.commit()
    set_actor(outsider)
    assert api.get(url(rw) + f"/revisions/{identity}").status_code == 200
    assert (
        api.post(
            url(rw) + "/revisions/drafts",
            json=owner_draft(rw, identity).model_dump(mode="json"),
        ).status_code
        == 403
    )
    # Administrator authoring is an existing scoped duty, separate from owner approval.
    outsider.role = "admin"
    rw.world.db.flush()
    draft = api.post(
        url(rw) + "/revisions/drafts",
        json=owner_draft(rw, identity).model_dump(mode="json"),
    )
    assert draft.status_code == 201, draft.text
    assert draft.json()["author"]["user_id"] == outsider.id
    assert all(
        row.approval_status == "pending" for row in rw.world.contract.data_products
    )
    assert api.get(url(rw) + "/revisions/999999999").status_code == 404
    app.dependency_overrides.pop(get_current_user)
    assert api.get(url(rw) + "/revisions").status_code == 401


def test_service_entry_points_enforce_identity_outside_http(
    revision_world: RevisionWorld,
) -> None:
    # A missing or disabled principal cannot bypass the route's authentication through direct service calls.
    rw = revision_world
    rw.world.owner.is_disabled = True
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        RevisionService(rw.world.db, rw.world.owner, rw.runtime)
    assert error.value.status_code == 403


def test_owner_cannot_enlarge_original_request_or_change_shared_terms(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # An owner may narrow an explicitly requested projection but cannot silently request new data for the consumer.
    rw = revision_world
    original = rw.initial.policies.columns[0]
    rw.initial.policies.columns[0] = original.model_copy(update={"action": "exclude"})
    identity = first(api, rw)
    set_actor(rw.world.owner)
    proposal = owner_draft(rw, identity)
    proposal.policies.columns[0] = original
    assert (
        api.post(
            url(rw) + "/revisions/drafts", json=proposal.model_dump(mode="json")
        ).status_code
        == 403
    )
    proposal = owner_draft(rw, identity)
    proposal.policies.shared_conditions.append("Changed shared terms")
    assert (
        api.post(
            url(rw) + "/revisions/drafts", json=proposal.model_dump(mode="json")
        ).status_code
        == 403
    )
    proposal = owner_draft(rw, identity)
    proposal.odcs_document["version"] = "2.0.0"
    assert (
        api.post(
            url(rw) + "/revisions/drafts", json=proposal.model_dump(mode="json")
        ).status_code
        == 403
    )


def test_current_pointer_inconsistency_is_not_silently_repaired(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # Revision numbering and expected-current checks must agree with the persisted DUC pointer.
    rw = revision_world
    identity = first(api, rw)
    set_actor(rw.world.owner)
    rw.world.contract.current_revision_id = None
    rw.world.db.flush()
    result = api.post(
        url(rw) + "/revisions/drafts",
        json=owner_draft(rw, identity).model_dump(mode="json"),
    )
    assert result.status_code == 409
    assert (
        rw.world.db.scalar(select(func.count()).select_from(DataUseContractRevision))
        == 1
    )


def test_cross_contract_revision_ids_cannot_be_compared(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # The query's revision IDs must belong to the route contract even though catalogue read access is shared.
    rw = revision_world
    identity = first(api, rw)
    result = api.get(
        f"/data-use-contracts/{rw.world.contract.id + 999}/revisions/compare?from_revision_id={identity}&to_revision_id={identity}"
    )
    assert result.status_code == 404


def test_non_adjacent_comparison_retains_each_products_recorded_actor(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # The final DUC event's actor must not be attributed to another owner's earlier scope change.
    rw = revision_world
    initial = first(api, rw)
    set_actor(rw.world.owner)
    second_response = api.post(
        url(rw) + "/revisions/drafts",
        json=owner_draft(rw, initial).model_dump(mode="json"),
    )
    assert second_response.status_code == 201, second_response.text
    second = second_response.json()
    set_actor(rw.world.requester)
    third = rw.initial.model_copy(deep=True)
    third.expected_revision_id = second["id"]
    third.odcs_document.update(
        {key: second["odcs_document"][key] for key in ("version", "status")}
    )
    third.idempotency_key = uuid4()
    third.policies = type(third.policies).model_validate(second["policies"])
    third.policies.columns[-1].action = "exclude"
    third.policies.columns[-1].reason = "Second owner's restriction"
    response = api.post(
        url(rw) + "/revisions/drafts", json=third.model_dump(mode="json")
    )
    assert response.status_code == 201, response.text
    diff = api.get(
        url(rw)
        + f"/revisions/compare?from_revision_id={initial}&to_revision_id={response.json()['id']}"
    ).json()
    actors = {
        product["data_product_id"]: product["tables"][0]["columns"][0]["changes"][0][
            "actor"
        ]["user_id"]
        for product in diff["products"]
    }
    assert actors == {
        rw.world.products[0].id: rw.world.owner.id,
        rw.world.products[1].id: rw.world.requester.id,
    }


def test_effective_endpoint_returns_only_a_recorded_approved_snapshot(
    api: TestClient, revision_world: RevisionWorld
) -> None:
    # This persistence fixture supplies a future workflow result; no public approval behavior is activated.
    from app.data_use_contracts.policies import Author
    from app.data_use_contracts.revisions import append_revision

    rw = revision_world
    identity = first(api, rw)
    root = rw.world.db.get(DataUseContractRevision, identity)
    assert root is not None
    approved = append_revision(
        rw.world.db,
        rw.world.contract.id,
        revision_type="approval",
        revision_status="approved",
        parent_revision_id=identity,
        odcs_api_version=root.odcs_api_version,
        odcs_document=root.odcs_document,
        policies=AccessPolicies.model_validate(root.addendums),
        author=Author(user_id=rw.world.owner.id),
        change_summary="Recorded approval fixture",
    )
    rw.world.contract.effective_revision_id = approved.id
    rw.world.db.flush()
    response = api.get(url(rw) + "/revisions/effective?include_document=true")
    assert response.status_code == 200, response.text
    assert response.json()["id"] == approved.id and response.json()["is_effective"]
    assert response.json()["odcs_document"] == {
        **rw.initial.odcs_document,
        "version": "2",
        "status": "active",
    }
    comparison = api.get(
        url(rw)
        + f"/revisions/compare?from_revision_id={identity}&to_revision_id={approved.id}"
    ).json()
    assert comparison["products"] == [] and comparison["shared_changes"] == []
    assert comparison["complete"] is False
    rw.world.contract.effective_revision_id = identity
    rw.world.db.flush()
    assert api.get(url(rw) + "/revisions/effective").status_code == 409


def test_openapi_publishes_typed_revision_and_policy_contracts(api: TestClient) -> None:
    # Generated clients consume these real schemas instead of a second set of handwritten interface types.
    response = api.get("/openapi.json")
    assert response.status_code == 200, response.text
    schema = response.json()
    paths = schema["paths"]
    assert "/data-use-contracts/{contract_id}/revisions/drafts" in paths
    request_schema = paths["/data-use-contracts/{contract_id}/revisions/drafts"][
        "post"
    ]["requestBody"]["content"]["application/json"]["schema"]
    assert request_schema["$ref"].endswith("/DraftRevisionRequest")
    models = schema["components"]["schemas"]
    assert {
        "data_product_id",
        "table_asset_id",
        "column_asset_id",
        "action",
        "masking_policy_id",
        "masking_policy_version",
        "parameters",
        "reason",
    } <= models["ColumnPolicy"]["properties"].keys()
    assert any(name.split("-")[0] == "FilterGroup" for name in models)
    assert "RevisionErrorResponse" in models
