"""Real MySQL submissions generate complete immutable ODCS v3.2 consumer intent."""

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest
import yaml
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.audit.model import AuditRecord
from app.classifications.definitions import ClassificationTargetType
from app.classifications.model import Classification, ClassificationAssignment
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.data_use_contracts import access_request_service, generation, service
from app.data_use_contracts.filter_predicates import FilterComparison
from app.data_use_contracts.generation import (
    generate_initial_document,
    persist_initial_revision,
)
from app.data_use_contracts.models import DataUseContract, DataUseContractRevision
from app.data_use_contracts.odcs_extension import (
    ASSET_PROPERTY,
    SCOPE_PROPERTY,
    AssetIdentity,
    ContractScope,
    custom_value,
    effective_access,
)
from app.data_use_contracts.odcs_validation import PinnedODCSValidator
from app.data_use_contracts.policies import AccessPolicies
from app.data_use_contracts.revision_runtime import get_revision_runtime
from app.data_use_contracts.revision_schemas import (
    PolicyValidationRequest,
    ProposedRevision,
    RowFilterPolicy,
    TableAccessDecision,
)
from app.data_use_contracts.revision_service import RevisionService
from app.data_use_contracts.schemas import (
    DataUseContractCreate,
    DataUseContractRequest,
    ReviewedRequestScope,
)
from app.data_use_contracts.semantic_validation import validate_marketplace_extension
from app.main import app
from app.users.model import User
from tests.data_use_contracts.test_data_use_contracts_mysql import World  # noqa: F401
from tests.data_use_contracts.test_data_use_contracts_mysql import world as world
from tests.duc_catalogue_fixtures import Catalogue, populate_products

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated migrated MySQL _test schema",
)


@dataclass
class GeneratedWorld:
    # Two accountable owners, five tables and forty columns are representative data, never a production cardinality rule.
    world: World
    catalogue: Catalogue
    owner_two: User


@pytest.fixture
def generated_world(world: World) -> GeneratedWorld:
    # Keep the historical manually created DUC without revisions while new submissions use current owners and technical scope.
    second = User(username=f"owner-two-{uuid4().hex}", password="unused", email="")
    world.db.add(second)
    world.db.flush()
    world.products[1].data_product_owner_id = second.id
    catalogue = populate_products(world.db, world.products, representative=True)
    for product, code in zip(world.products, ("CONFIDENTIAL", "INTERNAL"), strict=True):
        definition = world.db.scalar(
            select(Classification).where(Classification.code == code)
        )
        assert definition is not None
        world.db.add(
            ClassificationAssignment(
                target_type=ClassificationTargetType.DATA_PRODUCT.value,
                target_id=product.id,
                classification_id=definition.id,
                created_by=world.requester.id,
            )
        )
    world.db.flush()
    # Commit fixture setup into the outer rollback-isolated transaction so submission failure rolls back only its own writes.
    world.db.commit()
    return GeneratedWorld(world, catalogue, second)


def request(w: World, *, one: bool = False) -> DataUseContractCreate:
    # Public submission bodies still select Products; their mapped physical projection is resolved by the server.
    return DataUseContractCreate(
        use_case_activity_id=w.contract.use_case_activity_id,
        data_product_ids=[product.id for product in w.products[:1]]
        if one
        else [product.id for product in w.products],
        purpose="Regional risk analysis",
        justification="Reviewed consumer intent",
        start_date=date(2026, 1, 1),
    )


def revision(w: World, contract: DataUseContract) -> DataUseContractRevision:
    # Initial evidence is selected by its contract and revision number, never by global row counts.
    row = w.db.scalar(
        select(DataUseContractRevision).where(
            DataUseContractRevision.data_use_contract_id == contract.id,
            DataUseContractRevision.revision_number == 1,
        )
    )
    assert row is not None
    return row


def test_requester_scope_preview_and_first_revision(
    generated_world: GeneratedWorld,
) -> None:
    # Preview all Products without creating contract records, then save the reviewed policies atomically.
    w = generated_world.world
    data = request(w)
    count = w.db.scalar(select(func.count()).select_from(DataUseContract))
    preview = service.preview_request_scope(data, w.db, w.requester)
    assert w.db.scalar(select(func.count()).select_from(DataUseContract)) == count
    assert len(preview.bindings) == 5
    assert set(preview.product_classifications.values()) == {"CONFIDENTIAL", "INTERNAL"}
    assert {binding.data_product_id for binding in preview.bindings} == set(
        data.data_product_ids
    )

    policies = preview.policies.model_copy(deep=True)
    excluded, filtered = preview.bindings[:2]
    policies.tables = [
        TableAccessDecision(
            data_product_id=excluded.data_product_id,
            table_asset_id=excluded.table_asset_id,
            action="exclude",
            reason="Not required for analysis",
        )
    ]
    available = [
        column
        for column in policies.columns
        if column.table_asset_id == filtered.table_asset_id
    ]
    numeric, text = available[:2]
    numeric.action = "exclude"
    text.action = "mask"
    text.masking_policy_id, text.masking_policy_version = "redact", "1"
    text.parameters, text.expected_output_type = {"replacement": "[REDACTED]"}, "string"
    policies.row_filters = [
        RowFilterPolicy(
            filter_id=uuid4(),
            data_product_id=numeric.data_product_id,
            table_asset_id=numeric.table_asset_id,
            predicate=FilterComparison(
                op="eq", column_asset_id=numeric.column_asset_id, parameter="allowed"
            ),
            referenced_column_asset_ids=[numeric.column_asset_id],
            parameters={"allowed": 42},
            reason="Requested rows",
        )
    ]

    request_body = DataUseContractRequest(
        **data.model_dump(),
        reviewed_scope=ReviewedRequestScope(fingerprint="0" * 64, policies=policies),
    )
    with pytest.raises(HTTPException) as changed:
        service.create_data_use_contract(request_body, w.db, w.requester)
    assert changed.value.status_code == 409
    assert w.db.scalar(select(func.count()).select_from(DataUseContract)) == count
    request_body.reviewed_scope = ReviewedRequestScope(
        fingerprint=preview.fingerprint, policies=policies
    )
    contract = service.create_data_use_contract(request_body, w.db, w.requester)
    w.db.refresh(contract)
    assert contract.request_risk == "high"
    row = revision(w, contract)
    assert row.odcs_yaml is not None
    scope = ContractScope.model_validate(
        custom_value(yaml.safe_load(row.odcs_yaml), SCOPE_PROPERTY)
    )
    assert scope.policies == policies
    assert scope.effective_access == effective_access(policies)
    assert scope.filter_previews[0].parameters == {"p0": 42}

    # The copied Product Owner receives the submitted scope as the starting revision for approval.
    owner = RevisionService(w.db, w.owner, get_revision_runtime()).pointer(
        contract.id, False, True
    )
    assert owner.policies == policies
    assert owner.bindings == preview.bindings


def test_consolidated_submission_preserves_forty_columns_and_two_owner_assignments(
    generated_world: GeneratedWorld,
    tmp_path: Path,
) -> None:
    # The complete consumer request precedes owner decisions and remains recoverable as immutable Revision 1.
    w, fixture = generated_world.world, generated_world.catalogue
    contract = service.create_data_use_contract(request(w), w.db, w.requester)
    row = revision(w, contract)
    assert row.revision_type == "requested" and row.revision_status == "committed"
    assert (
        row.revision_number == 1
        and row.parent_revision_id is None
        and row.submitted_at is not None
    )
    assert (
        contract.current_revision_id == row.id
        and contract.effective_revision_id is None
    )
    assert {approval.data_product_owner_id for approval in contract.data_products} == {
        w.owner.id,
        generated_world.owner_two.id,
    }
    assert all(
        approval.approval_status == "pending" for approval in contract.data_products
    )
    assert contract.use_case_id == w.case.id
    assert contract.use_case_activity_id == w.contract.use_case_activity_id
    assert row.odcs_yaml is not None
    document = yaml.safe_load(row.odcs_yaml)
    assert document == row.odcs_document
    assert document["apiVersion"] == "v3.2.0" and "models" not in document
    assert PinnedODCSValidator().validate(document, "v3.2.0") == []
    # Export the actual validated fixture document for inspection and documentation, without changing application records.
    (tmp_path / "generated-odcs-v3.2.0.json").write_text(
        json.dumps(document, indent=2) + "\n"
    )
    objects = document["schema"]
    assert isinstance(objects, list) and len(objects) == 5
    assert sum(len(item["properties"]) for item in objects) == 40
    assert (
        len({item["id"] for item in objects})
        == len({item["name"] for item in objects})
        == 5
    )
    assert {item["physicalName"] for item in objects} >= {
        "prod.customer.customer_profile",
        "finance.customer.customer_profile",
    }
    scope = ContractScope.model_validate(custom_value(document, SCOPE_PROPERTY))
    assert scope.data_use_contract_id == contract.id
    assert scope.use_case_activity_id == contract.use_case_activity_id
    assert len(scope.policies.columns) == 40 and all(
        column.action == "include" for column in scope.policies.columns
    )
    assert scope.policies.row_filters == [] and scope.filter_previews == []
    assert scope.effective_access == effective_access(scope.policies)
    assert len(scope.effective_access or []) == 5
    assert (
        sum(len(table.column_asset_ids) for table in scope.effective_access or []) == 40
    )
    assert len(AccessPolicies.model_validate(row.addendums).products) == 2
    for table in objects:
        identity = AssetIdentity.model_validate(custom_value(table, ASSET_PROPERTY))
        assert identity.table_asset_id in {asset.id for asset in fixture.tables}
        if identity.location.source_type == "databricks_unity_catalog":
            assert (
                identity.location.environment,
                identity.location.cloud,
                identity.location.workspace,
                identity.location.metastore,
            ) == ("prod", "azure", "workspace-a", "metastore-a")
        for column in table["properties"]:
            child = AssetIdentity.model_validate(custom_value(column, ASSET_PROPERTY))
            assert child.table_asset_id == identity.table_asset_id
            assert child.location.source_system_id == identity.location.source_system_id
            assert column["classification"] in {"CONFIDENTIAL", "INTERNAL"}
            assert isinstance(column["required"], bool)
    assert w.contract.current_revision_id is None


def test_one_product_deterministic_json_yaml_round_trip_and_original_recovery(
    generated_world: GeneratedWorld,
) -> None:
    # Reordering catalogue queries or serializers must not change generated consumer evidence.
    w = generated_world.world
    first = generate_initial_document(w.db, w.contract)
    again = generate_initial_document(w.db, w.contract)
    assert first.model_dump(mode="json") == again.model_dump(mode="json")
    assert (
        json.loads(json.dumps(first.odcs_document))
        == yaml.safe_load(yaml.safe_dump(first.odcs_document))
        == first.odcs_document
    )
    row = service.create_data_use_contract(request(w, one=True), w.db, w.requester)
    saved = revision(w, row)
    assert len(json.loads(json.dumps(saved.odcs_document))["schema"]) == 3
    original = json.dumps(saved.odcs_document, sort_keys=True)
    from app.data_use_contracts.owner_workflow import OwnerWorkflow

    confirmation = OwnerWorkflow(w.db, w.owner).scope(row.id, w.products[0].id)
    service.approve_data_product(
        row.id,
        w.products[0].id,
        w.db,
        w.owner,
        expected_revision_id=confirmation.revision_id,
        approved_scope_hash=confirmation.scope_hash,
        idempotency_key=uuid4(),
    )
    assert json.dumps(revision(w, row).odcs_document, sort_keys=True) == original
    assert persist_initial_revision(w.db, row, w.requester).id == saved.id


@pytest.mark.parametrize(
    "problem",
    [
        "missing_location",
        "excluded_asset",
        "wrong_source",
        "wrong_parent",
        "unsupported_type",
        "missing_type",
        "ambiguous_location",
    ],
)
def test_generation_errors_roll_back_contract_and_revision_atomically(
    generated_world: GeneratedWorld, problem: str
) -> None:
    # An incomplete physical request may not leave approval records or a partly generated submission behind.
    w, fixture = generated_world.world, generated_world.catalogue
    table, column = fixture.tables[0], fixture.columns[0][0]
    if problem == "missing_location":
        table.external_qualified_name = None
    elif problem == "excluded_asset":
        # A retained Product link cannot silently disappear from the submitted consumer projection.
        table.scan_eligible = False
    elif problem == "wrong_source":
        column.source_system_id = fixture.sources[1].id
    elif problem == "wrong_parent":
        assert column.external_qualified_name is not None
        column.external_qualified_name = column.external_qualified_name.replace(
            "/customer_profile/", "/other_table/"
        )
    elif problem == "ambiguous_location":
        # Native-ID uniqueness deliberately permits path reuse, so semantic validation must detect an available duplicate.
        w.db.add(
            Asset(
                name="Conflicting inventory record",
                asset_type=table.asset_type,
                source_system_id=table.source_system_id,
                external_id=uuid4().hex,
                external_qualified_name=table.external_qualified_name,
            )
        )
    else:
        attribute = w.db.scalar(
            select(AssetAttributeValue)
            .join(
                AssetAttributeType,
                AssetAttributeType.id == AssetAttributeValue.attribute_type_id,
            )
            .where(
                AssetAttributeValue.asset_id == column.id,
                AssetAttributeType.code == "native_type",
            )
        )
        assert attribute is not None
        if problem == "missing_type":
            w.db.delete(attribute)
        else:
            attribute.value_text = "UNSUPPORTED_VECTOR_PAYLOAD"
    w.db.flush()
    before = w.db.scalar(select(func.count()).select_from(DataUseContract))
    with pytest.raises(HTTPException) as error:
        service.create_data_use_contract(request(w), w.db, w.requester)
    assert error.value.status_code == 422
    assert json.loads(json.dumps(error.value.detail))[0]["layer"] == "marketplace"
    assert w.db.scalar(select(func.count()).select_from(DataUseContract)) == before
    assert w.db.scalar(select(func.count()).select_from(DataUseContractRevision)) == 0


def test_official_validation_failure_rolls_back_submission(
    generated_world: GeneratedWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Real official validation remains mandatory even for documents produced by trusted generator code.
    w = generated_world.world
    original = generation.generate_initial_document

    def malformed(*args, **kwargs) -> ProposedRevision:
        # Deliberately corrupt only standard content to exercise the real pinned validator, not a fake accepting adapter.
        proposal = original(*args, **kwargs)
        proposal.odcs_document["kind"] = "WrongContractDialect"
        return proposal

    monkeypatch.setattr(generation, "generate_initial_document", malformed)
    before = w.db.scalar(select(func.count()).select_from(DataUseContract))
    with pytest.raises(HTTPException) as error:
        service.create_data_use_contract(request(w), w.db, w.requester)
    assert (
        error.value.status_code == 422
        and json.loads(json.dumps(error.value.detail))[0]["layer"] == "official"
    )
    assert w.db.scalar(select(func.count()).select_from(DataUseContract)) == before


def test_direct_and_reviewed_submissions_are_idempotent(
    generated_world: GeneratedWorld,
) -> None:
    # Both entry points converge on one committed root while intentional requests with different keys remain distinct.
    w = generated_world.world
    key = uuid4()
    first = service.create_data_use_contract(
        request(w), w.db, w.requester, request_key=key
    )
    replay = service.create_data_use_contract(
        request(w), w.db, w.requester, request_key=key
    )
    assert first.id == replay.id and revision(w, first).id == first.current_revision_id
    changed = request(w).model_copy(update={"purpose": "Different intent"})
    with pytest.raises(HTTPException) as error:
        service.create_data_use_contract(changed, w.db, w.requester, request_key=key)
    assert error.value.status_code == 409
    reviewed_key = uuid4()
    prepared = access_request_service.prepare(
        request(w), reviewed_key, w.db, w.requester
    )
    # A prepared review has no Contract yet; its audit evidence belongs to the validated Use Case.
    preparation = w.db.scalar(
        select(AuditRecord).where(
            AuditRecord.object_type == "access_request_review",
            AuditRecord.object_id == str(prepared.id),
            AuditRecord.operation == "create",
        )
    )
    assert preparation is not None
    assert (preparation.subject_type, preparation.subject_id) == (
        "use_case",
        str(w.case.id),
    )
    assert preparation.user_id == w.requester.id
    assert preparation.changes is not None
    assert preparation.changes["information"] == {
        "changed": True,
        "value_policy": "redacted",
    }
    submitted = access_request_service.submit(reviewed_key, w.db, w.requester)
    replayed = access_request_service.submit(reviewed_key, w.db, w.requester)
    assert submitted.contract_id == replayed.contract_id
    submission = w.db.scalar(
        select(AuditRecord).where(
            AuditRecord.object_type == "access_request_review",
            AuditRecord.object_id == str(prepared.id),
            AuditRecord.operation == "update",
        )
    )
    assert submission is not None
    assert (submission.subject_type, submission.subject_id) == (
        "data_use_contract",
        str(submitted.contract_id),
    )
    assert w.db.scalar(select(func.count()).select_from(DataUseContractRevision)) == 2


def test_stable_extension_rejects_changed_identity_and_untrusted_where(
    generated_world: GeneratedWorld,
) -> None:
    # A valid standard document can still contain invalid Marketplace metadata; semantic checks reject that mismatch.
    w = generated_world.world
    proposal = generate_initial_document(w.db, w.contract)
    document = json.loads(json.dumps(proposal.odcs_document))
    proposal.odcs_document = document
    extension = document["schema"][0]["customProperties"][0]["value"]
    extension["table_asset_id"] = 2147483647
    assert PinnedODCSValidator().validate(proposal.odcs_document, "v3.2.0") == []
    with pytest.raises(HTTPException) as error:
        validate_marketplace_extension(w.db, w.contract, proposal, [])
    assert error.value.status_code == 422


def test_nested_column_relationships_use_real_containment(
    generated_world: GeneratedWorld,
) -> None:
    # Transparent namespace nesting does not flatten columns into an unrelated or guessed parent table.
    w, catalogue = generated_world.world, generated_world.catalogue
    table, column = catalogue.tables[0], catalogue.columns[0][0]
    contains = w.db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    namespace_type = w.db.scalar(select(AssetType).where(AssetType.code == "schema"))
    assert contains and namespace_type
    w.db.execute(
        delete(AssetRelationship).where(
            AssetRelationship.source_asset_id == table.id,
            AssetRelationship.target_asset_id == column.id,
            AssetRelationship.relationship_type_id == contains.id,
        )
    )
    assert table.external_qualified_name is not None
    namespace = Asset(
        name="Nested column context",
        asset_type=namespace_type,
        source_system_id=table.source_system_id,
        # The transparent namespace still needs a catalog admitted by its Unity connection.
        external_qualified_name=(
            table.external_qualified_name.rsplit("/", 2)[0] + "/nested_column_context"
        ),
    )
    w.db.add(namespace)
    w.db.flush()
    w.db.add_all(
        [
            AssetRelationship(
                source_asset_id=table.id,
                target_asset_id=namespace.id,
                relationship_type_id=contains.id,
            ),
            AssetRelationship(
                source_asset_id=namespace.id,
                target_asset_id=column.id,
                relationship_type_id=contains.id,
            ),
        ]
    )
    w.db.flush()
    proposal = generate_initial_document(w.db, w.contract)
    assert sum(len(table.columns) for table in proposal.bindings) == 40
    assert proposal.bindings[0].columns[0].column_asset_id == column.id


def test_identical_three_part_names_remain_distinct_across_source_environments(
    world: World,
) -> None:
    # Canonical three-part identifiers alone cannot distinguish two registered workspaces or environments.
    populate_products(world.db, world.products, representative=True, all_unity=True)
    proposal = generate_initial_document(world.db, world.contract)
    document = json.loads(json.dumps(proposal.odcs_document))
    identical = [
        item
        for item in document["schema"]
        if item["physicalName"] == "prod.customer.customer_profile"
    ]
    assert len(identical) == 2
    identities = [
        AssetIdentity.model_validate(custom_value(item, ASSET_PROPERTY))
        for item in identical
    ]
    assert len({item.location.source_system_id for item in identities}) == 2
    assert len({item.location.canonical_uri for item in identities}) == 2
    assert {item.location.environment for item in identities} == {"prod", "test"}
    assert PinnedODCSValidator().validate(document, "v3.2.0") == []


def test_column_only_product_mapping_preserves_exact_projection(
    generated_world: GeneratedWorld,
) -> None:
    # Mapping one column requests that projection, rather than silently including its entire unassigned physical table.
    from app.data_products.model import DataProductAsset

    w, catalogue = generated_world.world, generated_world.catalogue
    table, column = catalogue.tables[0], catalogue.columns[0][0]
    w.db.execute(delete(DataProductAsset).where(DataProductAsset.asset_id == table.id))
    w.db.add(DataProductAsset(data_product_id=w.products[0].id, asset_id=column.id))
    w.db.flush()
    saved = service.create_data_use_contract(request(w), w.db, w.requester)
    row = revision(w, saved)
    scope = ContractScope.model_validate(
        custom_value(row.odcs_document, SCOPE_PROPERTY)
    )
    assert [
        item.column_asset_id
        for item in scope.policies.columns
        if item.table_asset_id == table.id
    ] == [column.id]
    assert len(scope.policies.columns) == 33


def test_missing_historical_identity_does_not_ambiguate_current_location(
    generated_world: GeneratedWorld,
) -> None:
    # A retired native identity can retain its path without making the one current requested Asset ambiguous.
    w, table = generated_world.world, generated_world.catalogue.tables[0]
    w.db.add(
        Asset(
            name="Historical replaced table",
            asset_type=table.asset_type,
            source_system_id=table.source_system_id,
            external_id=uuid4().hex,
            external_qualified_name=table.external_qualified_name,
            status="missing",
        )
    )
    w.db.flush()
    contract = service.create_data_use_contract(request(w), w.db, w.requester)
    assert revision(w, contract).revision_number == 1


def test_rest_submission_header_and_revision_reads(
    generated_world: GeneratedWorld,
) -> None:
    # A timed-out direct submission can retry its HTTP key and read exactly one automatically captured revision.
    w = generated_world.world
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: w.db
    app.dependency_overrides[get_current_user] = lambda: w.requester
    try:
        with TestClient(app) as client:
            headers = {"Idempotency-Key": str(uuid4())}
            first = client.post(
                "/data-use-contracts",
                json=request(w).model_dump(mode="json"),
                headers=headers,
            )
            assert first.status_code == 201, first.text
            replay = client.post(
                "/data-use-contracts",
                json=request(w).model_dump(mode="json"),
                headers=headers,
            )
            assert (
                replay.status_code == 201 and replay.json()["id"] == first.json()["id"]
            )
            path = f"/data-use-contracts/{first.json()['id']}/revisions"
            response = client.get(path)
            assert response.status_code == 200 and response.json()["total"] == 1
            assert response.json()["items"][0]["validation_status"] == "valid"
            assert client.get(path + "/effective").status_code == 404
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_excluded_filter_column_and_generated_where_are_validated(
    generated_world: GeneratedWorld,
) -> None:
    # A predicate can use an excluded output column; only its structured AST is executable future intent.
    w = generated_world.world
    contract = service.create_data_use_contract(request(w), w.db, w.requester)
    proposal = generate_initial_document(w.db, contract)
    proposal.expected_revision_id = contract.current_revision_id
    column = proposal.policies.columns[0]
    column.action = "exclude"
    proposal.policies.row_filters = [
        RowFilterPolicy(
            filter_id=uuid4(),
            data_product_id=column.data_product_id,
            table_asset_id=column.table_asset_id,
            predicate=FilterComparison(
                op="eq", column_asset_id=column.column_asset_id, parameter="region"
            ),
            referenced_column_asset_ids=[column.column_asset_id],
            parameters={"region": 42},
            reason="Approved region constraint",
        )
    ]
    checked = RevisionService(w.db, w.owner, get_revision_runtime())
    preview = checked.validate_policy(
        contract.id,
        PolicyValidationRequest(
            expected_revision_id=contract.current_revision_id,
            policies=proposal.policies,
        ),
    )
    assert preview.previews[0].where_preview == "WHERE `column_0` = :p0"
    assert preview.previews[0].parameters == {"p0": 42}
    portable = ContractScope.model_validate(
        custom_value(proposal.odcs_document, SCOPE_PROPERTY)
    )
    portable.policies, portable.filter_previews = proposal.policies, preview.previews
    proposal.odcs_document["customProperties"] = [
        {
            "vendor": "marketplace",
            "property": SCOPE_PROPERTY,
            "value": portable.model_dump(mode="json"),
        }
    ]
    assert checked.validate(contract.id, proposal).valid
    assert contract.current_revision_id == revision(w, contract).id
    portable.filter_previews[0].where_preview = "WHERE 1=1; DROP TABLE customers"
    proposal.odcs_document["customProperties"] = [
        {
            "vendor": "marketplace",
            "property": SCOPE_PROPERTY,
            "value": portable.model_dump(mode="json"),
        }
    ]
    with pytest.raises(HTTPException) as rejected:
        checked.validate(contract.id, proposal)
    assert rejected.value.status_code == 422


def test_minimal_mask_catalog_validates_defaults_and_rejects_sql(
    generated_world: GeneratedWorld,
) -> None:
    # Redaction is an approved typed policy, never a caller-provided SQL implementation or an anonymity claim.
    w = generated_world.world
    contract = service.create_data_use_contract(request(w), w.db, w.requester)
    proposal = generate_initial_document(w.db, contract)
    proposal.expected_revision_id = contract.current_revision_id
    column = proposal.policies.columns[1]
    column.action, column.masking_policy_id, column.masking_policy_version = (
        "mask",
        "redact",
        "1",
    )
    column.expected_output_type = "string"
    portable = ContractScope.model_validate(
        custom_value(proposal.odcs_document, SCOPE_PROPERTY)
    )
    portable.policies = proposal.policies
    proposal.odcs_document["customProperties"] = [
        {
            "vendor": "marketplace",
            "property": SCOPE_PROPERTY,
            "value": portable.model_dump(mode="json"),
        }
    ]
    checked = RevisionService(w.db, w.owner, get_revision_runtime())
    assert checked.validate(contract.id, proposal).valid
    column.parameters = {"sql": "arbitrary_function(secret_column)"}
    portable.policies = proposal.policies
    proposal.odcs_document["customProperties"] = [
        {
            "vendor": "marketplace",
            "property": SCOPE_PROPERTY,
            "value": portable.model_dump(mode="json"),
        }
    ]
    with pytest.raises(HTTPException) as rejected:
        checked.validate(contract.id, proposal)
    assert rejected.value.status_code == 422
