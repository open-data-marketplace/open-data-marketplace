"""Stored ODCS artifacts and scoped approvals follow the new Data Product experience."""

from uuid import uuid4

import pytest
import yaml
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.core.database.session import engine
from app.data_products.model import DataProduct, DataProductAsset
from app.data_use_contracts import service
from app.data_use_contracts.models import DataUseContractRevision
from app.data_use_contracts.owner_workflow import OwnerAddendumRequest
from app.data_use_contracts.revision_diff import snapshot
from app.users.model import User
from tests.data_use_contracts.test_duc_generation_mysql import (
    generated_world as generated_world,
)
from tests.data_use_contracts.test_duc_generation_mysql import request, revision
from tests.data_use_contracts.test_duc_generation_mysql import world as world
from tests.data_use_contracts.test_duc_owner_workflow_mysql import (
    current_id,
    decide,
    workflow,
)
from tests.duc_catalogue_fixtures import populate_products

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test schema",
)


@pytest.mark.parametrize("selection", ["predecessor", "successor", "both"])
def test_same_family_requests_keep_independent_product_scope(
    generated_world, selection
):
    # A family may reuse physical Assets without giving one approval owner control over another requested Product.
    g, w = generated_world, generated_world.world
    old = w.products[0]
    successor = DataProduct(
        name="Shared successor",
        definition=old.definition,
        type=old.type,
        update_frequency=old.update_frequency,
        domain_id=old.domain_id,
        family_id=old.family_id,
        major_version=2,
        predecessor_id=old.id,
        data_product_owner_id=g.owner_two.id,
        certification_status=False,
        status="build",
    )
    w.db.add(successor)
    w.db.flush()
    links = list(
        w.db.scalars(
            select(DataProductAsset).where(DataProductAsset.data_product_id == old.id)
        )
    )
    w.db.add_all(
        DataProductAsset(
            data_product_id=successor.id,
            family_id=old.family_id,
            asset_id=link.asset_id,
        )
        for link in links
    )
    w.db.commit()
    ids = (
        [old.id]
        if selection == "predecessor"
        else [successor.id]
        if selection == "successor"
        else [old.id, successor.id]
    )
    contract = service.create_data_use_contract(
        request(w).model_copy(update={"data_product_ids": ids}), w.db, w.requester
    )
    first = revision(w, contract)
    scope = snapshot(first)
    assert {table.data_product_id for table in scope.tables} == set(ids)
    assert first.odcs_yaml is not None
    assert yaml.safe_load(first.odcs_yaml) == first.odcs_document
    if selection == "both":
        # The same physical column can have two independently reviewable requested projections.
        left = {
            table.table_asset_id
            for table in scope.tables
            if table.data_product_id == old.id
        }
        right = {
            table.table_asset_id
            for table in scope.tables
            if table.data_product_id == successor.id
        }
        assert left == right
        altered = scope.policies.model_copy(deep=True)
        next(
            column
            for column in altered.columns
            if column.data_product_id == successor.id
        ).action = "exclude"
        with pytest.raises(HTTPException) as rejected:
            workflow(g).addendum(
                contract.id,
                old.id,
                OwnerAddendumRequest(
                    expected_revision_id=first.id,
                    idempotency_key=uuid4(),
                    policies=altered,
                    reason="Forbidden other-owner edit",
                ),
            )
        assert rejected.value.status_code == 403
        assert contract.current_revision_id == first.id


@pytest.mark.parametrize("addendums", [False, True])
def test_three_owner_revisions_store_distinct_versions_and_final_yaml(
    generated_world, addendums
):
    # Each approval is evidence, even when the owner accepts the request without changing its policies.
    g, w = generated_world, generated_world.world
    third_owner = User(
        username=f"third-{uuid4().hex}", password="unused", email="third@example.test"
    )
    w.db.add(third_owner)
    w.db.flush()
    third = DataProduct(
        name="Third product",
        definition="Separate requested scope",
        type="subject-oriented",
        update_frequency="daily",
        domain_id=w.case.domain_id,
        data_product_owner_id=third_owner.id,
        certification_status=False,
    )
    w.db.add(third)
    w.db.flush()
    populate_products(w.db, [third])
    w.db.commit()
    products = [*w.products, third]
    contract = service.create_data_use_contract(
        request(w).model_copy(update={"data_product_ids": [p.id for p in products]}),
        w.db,
        w.requester,
    )
    first = revision(w, contract)
    original_yaml, original_hash = first.odcs_yaml, first.content_hash
    for product, owner in zip(
        products, [w.owner, g.owner_two, third_owner], strict=True
    ):
        if addendums:
            current = workflow(g, owner).revision(contract.id, current_id(contract))
            policies = snapshot(current).policies.model_copy(deep=True)
            next(
                column
                for column in policies.columns
                if column.data_product_id == product.id
            ).action = "exclude"
            workflow(g, owner).addendum(
                contract.id,
                product.id,
                OwnerAddendumRequest(
                    expected_revision_id=current.id,
                    idempotency_key=uuid4(),
                    policies=policies,
                    reason="Minimize this Product projection",
                ),
            )
        decide(g, contract, owner, product.id)
    rows = list(
        w.db.scalars(
            select(DataUseContractRevision)
            .where(DataUseContractRevision.data_use_contract_id == contract.id)
            .order_by(DataUseContractRevision.revision_number)
        )
    )
    assert len(rows) == (7 if addendums else 4)
    assert [row.odcs_document["version"] for row in rows] == [
        str(i) for i in range(1, len(rows) + 1)
    ]
    assert all(row.odcs_document["status"] == "proposed" for row in rows[:-1])
    assert rows[-1].odcs_document["status"] == "active"
    assert (
        contract.status == "approved" and contract.effective_revision_id == rows[-1].id
    )
    assert contract.implemented_revision_id is None
    assert all(yaml.safe_load(row.odcs_yaml) == row.odcs_document for row in rows)
    assert first.odcs_yaml == original_yaml and first.content_hash == original_hash
    # Raw database writes cannot overwrite stored declaration artifacts.
    with pytest.raises(DBAPIError):
        w.db.connection().execute(
            text("UPDATE data_use_contract_revision SET odcs_yaml=:value WHERE id=:id"),
            {"id": first.id, "value": "overwritten"},
        )
    w.db.rollback()


def test_requested_and_approved_yaml_use_the_same_mapping_order(generated_world):
    # Approving without restrictions should not reorder unchanged fields in the YAML diff.
    g, w = generated_world, generated_world.world
    contract = service.create_data_use_contract(request(w), w.db, w.requester)
    initial = revision(w, contract)
    assert initial.odcs_yaml is not None
    decide(g, contract, w.owner, w.products[0].id)
    decide(g, contract, g.owner_two, w.products[1].id)
    approved = workflow(g, g.owner_two).revision(contract.id, current_id(contract))
    assert approved.odcs_yaml is not None
    initial_schema = yaml.safe_load(initial.odcs_yaml)["schema"]
    approved_schema = yaml.safe_load(approved.odcs_yaml)["schema"]
    assert yaml.safe_dump(initial_schema, sort_keys=False) == yaml.safe_dump(
        approved_schema, sort_keys=False
    )


def test_stale_approval_hash_requires_current_owner_confirmation(generated_world):
    # A prior-format or changed fingerprint cannot finalize access without the owner's current confirmation.
    g, w = generated_world, generated_world.world
    contract = service.create_data_use_contract(request(w), w.db, w.requester)
    assigned = decide(g, contract, w.owner, w.products[0].id)
    assigned.approved_scope_hash = "0" * 64
    w.db.commit()
    decide(g, contract, g.owner_two, w.products[1].id)
    assert contract.status == "proposed"
    assert assigned.approval_status == "pending"
    assert assigned.approved_scope_hash is None
    assert assigned.decision_revision_id is None
    decide(g, contract, w.owner, w.products[0].id)
    assert contract.status == "approved"


def test_failed_final_artifact_validation_keeps_pending_decision(
    generated_world, monkeypatch
):
    # A failure while validating the actual final declaration rolls back both approval and new release evidence.
    g, w = generated_world, generated_world.world
    contract = service.create_data_use_contract(request(w), w.db, w.requester)
    decide(g, contract, w.owner, w.products[0].id)
    before = workflow(g).revision(contract.id, current_id(contract))
    from app.data_use_contracts.revision_runtime import get_revision_runtime
    from app.data_use_contracts.revision_schemas import ValidationIssue

    validator = get_revision_runtime().validator
    assert validator is not None
    original = type(validator).validate

    def reject_final(self, document, version):
        # Only the server-assigned final state fails; the incoming reviewed proposal still passes.
        if document.get("status") == "active":
            return [
                ValidationIssue(
                    layer="official",
                    code="ODCS_SCHEMA",
                    path="status",
                    message="Synthetic final artifact failure",
                )
            ]
        return original(self, document, version)

    monkeypatch.setattr(type(validator), "validate", reject_final)
    with pytest.raises(HTTPException):
        decide(g, contract, g.owner_two, w.products[1].id)
    assert contract.status == "proposed" and contract.current_revision_id == before.id
    assert contract.effective_revision_id is None
    assert before.odcs_yaml
