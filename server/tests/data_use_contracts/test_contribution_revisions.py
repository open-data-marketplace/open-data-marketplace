"""Revision authoring and supplier approval enforce contributions without disabling safe rejection."""

from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.data_use_contracts import service
from app.data_use_contracts.models import DataUseContractRevision
from app.domains.feature_scope import DomainFeatureScope
from tests.data_use_contracts.test_data_use_contracts_mysql import (
    pytestmark as pytestmark,
)
from tests.data_use_contracts.test_data_use_contracts_mysql import world as world
from tests.data_use_contracts.test_duc_generation_mysql import (
    generated_world as generated_world,
)
from tests.data_use_contracts.test_duc_owner_workflow_mysql import submit, workflow


def test_revisioned_approval_is_atomic_and_rejection_is_still_available(
    generated_world,
):
    # A prior scope preview never authorizes approval after the supplier's domain is restricted.
    g = generated_world
    w = g.world
    contract = submit(g)
    product = w.products[0]
    scope = workflow(g).scope(contract.id, product.id)
    before = w.db.scalar(select(func.count()).select_from(DataUseContractRevision))
    w.db.add(
        DomainFeatureScope(
            domain_id=product.domain_id, delivery_consumption_enabled=False
        )
    )
    w.db.commit()
    with pytest.raises(HTTPException) as denial:
        service.approve_data_product(
            contract.id,
            product.id,
            w.db,
            w.owner,
            expected_revision_id=scope.revision_id,
            approved_scope_hash=scope.scope_hash,
            idempotency_key=uuid4(),
        )
    assert denial.value.status_code == 403
    assert (
        w.db.scalar(select(func.count()).select_from(DataUseContractRevision)) == before
    )
    result = service.reject_data_product(
        contract.id,
        product.id,
        w.db,
        w.owner,
        "Do not proceed",
        expected_revision_id=scope.revision_id,
        idempotency_key=uuid4(),
    )
    assert result.approval_status == "rejected"
