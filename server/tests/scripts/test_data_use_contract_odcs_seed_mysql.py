"""Opt-in verification of the real seeded catalogue; never reset or clear its records."""

import os
from dataclasses import replace
from typing import cast
from uuid import uuid4

import pytest
import yaml
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.core.database.base import Base
from app.core.database.session import SessionLocal, engine
from app.data_products.model import DataProduct
from app.data_use_contracts import service
from app.data_use_contracts.models import (
    DataUseContract,
    DataUseContractDataProduct,
    DataUseContractRevision,
)
from app.data_use_contracts.odcs_validation import PinnedODCSValidator
from app.data_use_contracts.owner_workflow import (
    OwnerAddendumRequest,
    OwnerWorkflow,
    fingerprint,
)
from app.data_use_contracts.revision_diff import snapshot
from app.data_use_contracts.revision_runtime import get_revision_runtime
from app.data_use_contracts.revision_schemas import ValidationIssue
from app.use_cases.model import UseCaseActivity
from scripts import seed_data_use_contract_odcs as seeder
from scripts.reference_catalog import COUNTRIES

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_ODCS_SEED_INTEGRATION") != "1"
    or engine.url.database != "marketplace_test",
    reason="requires explicit opt-in to the dedicated seeded marketplace_test MySQL database",
)


@pytest.fixture
def db():
    # Caller-provided test configuration owns this non-resetting catalogue; negative mutations always roll back.
    with SessionLocal() as session:
        yield session
        session.rollback()


def inventory(db):
    # Snapshot business, technical, quality and contract rows, not merely row counts.
    names = (
        "data_product",
        "data_product_release",
        "data_product_asset",
        "asset",
        "asset_relationship",
        "use_case",
        "users",
        "classification_assignments",
        "data_quality_check",
        "data_quality_result",
        "data_use_contract",
        "data_use_contract_data_product",
        "data_use_contract_revision",
    )
    return {
        name: list(
            db.execute(
                select(Base.metadata.tables[name]).order_by(
                    Base.metadata.tables[name].c.id
                )
            )
        )
        for name in names
    }


def plans(db):
    # Resolve the exact same deterministic plan from current eligible published inventory.
    candidates, _ = seeder.eligible_products(db)
    return seeder.build_scenarios(candidates)


def contract_for(db, key):
    # Native immutable submission receipts identify seed records without magic database IDs.
    row = db.scalar(
        select(DataUseContractRevision).where(
            DataUseContractRevision.revision_number == 1,
            DataUseContractRevision.request_context["revision_request"][
                "submission_key"
            ].as_string()
            == str(seeder.seed_key(key)),
        )
    )
    assert row is not None
    return db.get_one(DataUseContract, row.data_use_contract_id)


def test_complete_seed_and_exact_idempotency(db):
    # The full lifecycle report must preserve every pre-existing entity and exact immutable artifact on rerun.
    before = inventory(db)
    report = seeder.run_seed(database_name="marketplace_test")
    assert report["created"] == 0 and report["preserved"] == 30 + 3 * len(COUNTRIES)
    assert (report["approved"], report["proposed"], report["rejected"]) == (
        24 + len(COUNTRIES),
        4 + len(COUNTRIES),
        2 + len(COUNTRIES),
    )
    assert report["validation_failures"] == 0 and report[
        "final_approved_documents"
    ] == 26 + len(COUNTRIES)
    assert all(
        cast(int, report[key]) > 0
        for key in (
            "excluded_tables",
            "excluded_columns",
            "masked_columns",
            "row_filters",
            "addendums",
        )
    )
    db.rollback()
    assert inventory(db) == before


def test_every_revision_and_pointer_are_valid(db):
    # Validate official documents, physical bindings, policies, ancestry, actor attribution and final fingerprints from MySQL.
    validator = PinnedODCSValidator()
    for scenario in plans(db):
        contract = contract_for(db, scenario.key)
        seeder.verify_scenario(db, scenario, contract)
        rows = list(
            db.scalars(
                select(DataUseContractRevision)
                .where(DataUseContractRevision.data_use_contract_id == contract.id)
                .order_by(DataUseContractRevision.revision_number)
            )
        )
        assert all(c.action == "include" for c in snapshot(rows[0]).policies.columns)
        for row in rows:
            assert validator.validate(row.odcs_document, row.odcs_api_version) == []
            assert yaml.safe_load(row.odcs_yaml) == row.odcs_document
            assert row.odcs_document["version"] == str(row.revision_number)
        assert contract.implemented_revision_id is None
        for assignment in contract.data_products:
            assert assignment.data_product.status == "published"
            assert assignment.data_product.current_published_release is not None
            assert (
                assignment.data_product.data_product_owner_id
                == assignment.data_product_owner_id
            )
            if assignment.approval_status == "approved":
                assert assignment.approved_scope_hash == fingerprint(
                    snapshot(rows[-1]), assignment.data_product_id
                )
                assert (
                    assignment.decision_actor_user_id
                    == assignment.data_product_owner_id
                )


@pytest.mark.parametrize("state", ["build", "design", "retired", "contained"])
def test_nonpublished_products_are_excluded(db, state):
    # A release history alone never makes a draft or forward-lifecycle Product requestable for this seed.
    product = db.scalar(
        select(DataProduct).where(
            DataProduct.status
            == (state if state in {"build", "design"} else "published")
        )
    )
    assert product is not None
    if state not in {"build", "design"}:
        # Forward transitions are valid fixtures; existing drafts demonstrate pre-publication exclusion without a downgrade.
        product.status = state
        db.flush()
    candidates, excluded = seeder.eligible_products(db)
    assert product.id not in {c.product.id for c in candidates}
    assert any(
        item["data_product_id"] == product.id and "Lifecycle" in str(item["reason"])
        for item in excluded
    )


def test_disabled_owner_is_excluded(db):
    # Existing owner assignments are never silently elevated, reassigned or enabled to create examples.
    selected = plans(db)[0].products[0]
    selected.owner.is_disabled = True
    db.flush()
    candidates, excluded = seeder.eligible_products(db)
    assert selected.product.id not in {c.product.id for c in candidates}
    assert any(
        item["data_product_id"] == selected.product.id
        and "owner" in str(item["reason"])
        for item in excluded
    )


def test_noncanonical_column_location_is_excluded(db):
    # Identity errors remain explicit; display names cannot stand in for connector-qualified locations.
    selected = plans(db)[0].products[0]
    column = selected.tables[0].columns[0]
    column.external_qualified_name = "not-a-physical-location"
    db.flush()
    candidates, excluded = seeder.eligible_products(db)
    assert selected.product.id not in {c.product.id for c in candidates}
    assert any(
        item["data_product_id"] == selected.product.id
        and "PHYSICAL_LOCATION" in str(item["reason"])
        for item in excluded
    )


def test_unaffected_approval_and_pending_amendment(db):
    # Owner B's changes retain A's signed access terms; a new request retains the older effective approved declaration.
    independent = contract_for(db, "multi-independent")
    rows = list(
        db.scalars(
            select(DataUseContractRevision)
            .where(DataUseContractRevision.data_use_contract_id == independent.id)
            .order_by(DataUseContractRevision.revision_number)
        )
    )
    assert len(rows) == 6
    product = plans(db)[8].products[0].product
    assert fingerprint(snapshot(rows[2]), product.id) == fingerprint(
        snapshot(rows[4]), product.id
    )
    amendment = contract_for(db, "pending-amendment")
    assert (
        amendment.status == "proposed"
        and amendment.current_revision_id != amendment.effective_revision_id
    )
    assert amendment.effective_revision_id is not None
    effective = db.get_one(DataUseContractRevision, amendment.effective_revision_id)
    assert (
        effective.revision_status == "approved"
        and effective.odcs_document["status"] == "active"
    )
    assert sorted(a.approval_status for a in amendment.data_products) == [
        "approved",
        "pending",
    ]


def test_owner_cannot_amend_another_product(db):
    # Even an existing approval owner cannot commit changes to another selected owner's Assets.
    scenario = next(p for p in plans(db) if p.key == "pending-owner")
    contract = contract_for(db, scenario.key)
    row = seeder.current_revision(db, contract)
    before = inventory(db)
    policies = snapshot(row).policies.model_copy(deep=True)
    foreign = next(
        c
        for c in policies.columns
        if c.data_product_id == scenario.products[1].product.id
        and c.action == "include"
    )
    foreign.action = "exclude"
    flow = OwnerWorkflow(db, scenario.products[0].owner, get_revision_runtime())
    with pytest.raises(HTTPException) as rejected:
        flow.addendum(
            contract.id,
            scenario.products[0].product.id,
            OwnerAddendumRequest(
                expected_revision_id=row.id,
                idempotency_key=uuid4(),
                policies=policies,
                reason="Forbidden other-owner edit",
            ),
        )
    assert rejected.value.status_code == 403
    assert inventory(db) == before


def test_invalid_official_document_rolls_back_submission(db, monkeypatch):
    # Official validation failure cannot leave a partial request or approval/revision rows.
    scenario = plans(db)[0]
    activity = UseCaseActivity(
        use_case_id=scenario.products[0].case.id,
        name="Validate data",
        description="Inspect published data",
    )
    db.add(activity)
    db.commit()
    before = inventory(db)
    monkeypatch.setattr(
        PinnedODCSValidator,
        "validate",
        lambda *args: [
            ValidationIssue(
                layer="official",
                code="TEST_INVALID",
                path="schema",
                message="Rejected generated document",
            )
        ],
    )
    with pytest.raises(HTTPException) as rejected:
        service.create_data_use_contract(
            seeder.request_data(scenario, activity.id),
            db,
            scenario.products[0].requester,
            request_key=uuid4(),
        )
    assert rejected.value.status_code == 422
    assert inventory(db) == before


def test_unknown_mask_is_rejected_without_a_revision(db):
    # Only reviewed redact/1 is usable; the seed cannot expand the production masking registry.
    scenario = next(p for p in plans(db) if p.key == "pending-owner")
    contract = contract_for(db, scenario.key)
    row = seeder.current_revision(db, contract)
    policies = snapshot(row).policies.model_copy(deep=True)
    column = next(
        c
        for c in policies.columns
        if c.data_product_id == scenario.products[1].product.id
    )
    column.action = "mask"
    column.masking_policy_id = "arbitrary-sql"
    column.masking_policy_version = "1"
    column.expected_output_type = "string"
    before = inventory(db)
    with pytest.raises(HTTPException) as rejected:
        OwnerWorkflow(db, scenario.products[1].owner, get_revision_runtime()).addendum(
            contract.id,
            scenario.products[1].product.id,
            OwnerAddendumRequest(
                expected_revision_id=row.id,
                idempotency_key=uuid4(),
                policies=policies,
                reason="Unreviewed mask must fail",
            ),
        )
    assert rejected.value.status_code == 422
    assert inventory(db) == before


def test_partial_or_changed_history_requires_explicit_reconciliation(db, monkeypatch):
    # A changed expected event sequence is rejected before any seed write, preserving manually reviewed evidence.
    original = seeder.build_scenarios
    before = inventory(db)

    def changed(candidates):
        # Model an interrupted or operator-modified scenario without actually deleting immutable rows.
        result = original(candidates)
        return (
            replace(result[0], steps=(*result[0].steps, seeder.Step(0, "exclude"))),
            *result[1:],
        )

    monkeypatch.setattr(seeder, "build_scenarios", changed)
    with pytest.raises(RuntimeError, match="partial or changed seed history"):
        seeder.run_seed(database_name="marketplace_test")
    db.rollback()
    assert inventory(db) == before


def test_foreign_keys_remain_enabled_and_reject_orphans(db):
    # Database integrity complements service checks and is never disabled for demonstration data.
    assert db.scalar(text("SHOW session_replication_role")) == "origin"
    absent = (db.scalar(select(func.max(DataUseContract.id))) or 0) + 100000
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            DataUseContractDataProduct(
                data_use_contract_id=absent,
                data_product_id=absent,
                data_product_owner_id=absent,
                approval_status="pending",
            )
        )
        db.flush()
    assert (
        db.scalar(
            select(func.count())
            .select_from(DataUseContractDataProduct)
            .outerjoin(DataUseContract)
            .where(DataUseContract.id.is_(None))
        )
        == 0
    )
