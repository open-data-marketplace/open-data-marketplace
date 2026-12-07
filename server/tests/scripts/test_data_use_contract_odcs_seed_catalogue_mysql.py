"""Validate expanded consumer examples against an independently migrated PostgreSQL catalogue."""

from collections import Counter

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.database.session import engine
from app.data_products.model import DataProduct
from app.data_use_contracts.models import (
    DataUseContract,
    DataUseContractDataProduct,
    DataUseContractRevision,
)
from app.data_use_contracts.policy_validation import validate_policy_document
from app.data_use_contracts.revision_diff import snapshot
from app.data_use_contracts.revision_runtime import get_revision_runtime
from app.data_use_contracts.semantic_validation import validate_marketplace_extension
from app.use_cases.model import UseCaseActivity
from scripts import seed_data_use_contract_odcs as seeder
from scripts.reference_catalog import COUNTRIES
from scripts.seed_application_domains_and_daps import seed as seed_daps
from scripts.seed_dap_technical_assets import seed as seed_technical_assets
from scripts.seed_domain_data_products import seed as seed_domain_products
from scripts.seed_reference_data import seed as seed_reference_data
from tests.scripts.seed_support import seed_policy_administrator

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


def test_expanded_domain_contracts_preserve_history_and_demonstrate_reuse(
    mysql_catalogue, monkeypatch: pytest.MonkeyPatch
):
    # Published DAP Products and real seeded column metadata are prerequisites, never fabricated bindings.
    isolated, _config = mysql_catalogue
    factory = sessionmaker(bind=isolated, autoflush=False, expire_on_commit=False)
    database_name = isolated.url.database
    assert database_name is not None
    with factory() as db:
        seed_reference_data(db)
        seed_policy_administrator(db)
        seed_daps(db)
        seed_technical_assets(db)
        seed_domain_products(db)
        activity_ids = set(db.scalars(select(UseCaseActivity.id)))
        candidates, excluded = seeder.eligible_products(db)
        assert len(candidates) == 17 + len(COUNTRIES), excluded
        customer = next(
            c for c in candidates if c.product.name == "Customer 360 Profile"
        )

    # An existing fifteen-scenario seed gains only the new scenarios, preserving immutable history.
    build = seeder.build_scenarios
    with monkeypatch.context() as legacy:
        legacy.setattr(
            seeder, "build_scenarios", lambda candidates: build(candidates)[:15]
        )
        first = seeder.run_seed(database_name=database_name, factory=factory)
    assert first["created"] == 15
    with factory() as db:
        original = {
            row.id: (row.odcs_yaml, row.content_hash)
            for row in db.scalars(select(DataUseContractRevision))
        }
    expanded = seeder.run_seed(database_name=database_name, factory=factory)
    assert expanded["created"] == 15 + 3 * len(COUNTRIES)
    assert expanded["preserved"] == 15
    assert (expanded["approved"], expanded["proposed"], expanded["rejected"]) == (
        24 + len(COUNTRIES),
        4 + len(COUNTRIES),
        2 + len(COUNTRIES),
    )
    assert expanded["validation_failures"] == 0
    assert expanded["final_approved_documents"] == 26 + len(COUNTRIES)

    # Customer reuse and unused Published Products coexist in the persisted contract catalogue.
    with factory() as db:
        assert set(db.scalars(select(UseCaseActivity.id))) == activity_ids
        assert (
            set(db.scalars(select(DataUseContract.use_case_activity_id)))
            <= activity_ids
        )
        usage = Counter(db.scalars(select(DataUseContractDataProduct.data_product_id)))
        assert usage[customer.product.id] >= 4
        published = set(
            db.scalars(select(DataProduct.id).where(DataProduct.status == "published"))
        )
        assert 6 < len(usage) < len(published)
        before = {
            row.id: (row.odcs_yaml, row.content_hash)
            for row in db.scalars(select(DataUseContractRevision))
        }
        assert all(before[key] == value for key, value in original.items())
    repeated = seeder.run_seed(database_name=database_name, factory=factory)
    assert repeated["created"] == 0 and repeated["preserved"] == 30 + 3 * len(COUNTRIES)
    with factory() as db:
        assert {
            row.id: (row.odcs_yaml, row.content_hash)
            for row in db.scalars(select(DataUseContractRevision))
        } == before
        # Unity-backed bindings must retain their actual server namespace and filter target.
        row = db.scalars(
            select(DataUseContractRevision).order_by(DataUseContractRevision.id)
        ).first()
        assert row is not None
        contract = db.get_one(DataUseContract, row.data_use_contract_id)
        proposal = seeder.proposal_for(row, snapshot(row).policies)
        servers = proposal.odcs_document["servers"]
        assert isinstance(servers, list) and isinstance(servers[0], dict)
        assert servers[0]["type"] == "databricks"
        servers[0]["catalog"] = "unrelated_catalog"
        with pytest.raises(HTTPException, match="SOURCE_LOCATION"):
            validate_marketplace_extension(db, contract, proposal, [])
        filtered = next(
            r
            for r in db.scalars(select(DataUseContractRevision))
            if snapshot(r).policies.row_filters
        )
        policies = snapshot(filtered).policies.model_copy(deep=True)
        policies.target = "mysql"
        with pytest.raises(HTTPException, match="FILTER_TARGET"):
            validate_policy_document(
                db,
                db.get_one(DataUseContract, filtered.data_use_contract_id),
                policies,
                customer.owner,
                get_revision_runtime().parameter_schemas,
            )
