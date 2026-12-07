"""Revision persistence and concurrency in an isolated PostgreSQL database."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import inspect, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.core.database.base import Base
from app.core.database.session import engine
from app.data_products.model import DataProductAsset
from app.data_use_contracts.models import DataUseContract, DataUseContractRevision
from app.data_use_contracts.models.revision import RevisionType
from app.data_use_contracts.policies import AccessPolicies, Author
from app.data_use_contracts.revisions import (
    MaskRegistry,
    append_revision,
    attach_decision_evidence,
    scope_hash,
)
from app.domains.model import Domain
from app.external_agents.model import ExternalAgent
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User
from tests.data_use_contracts import test_data_use_contracts_mysql as legacy
from tests.data_use_contracts.test_data_use_contracts_mysql import World

# Reuse the existing rollback-isolated DUC catalogue fixture.
world = legacy.world

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


def append(
    world: World,
    *,
    revision_type: RevisionType = "requested",
    author: Author | None = None,
    parent_revision_id: int | None = None,
    policies: AccessPolicies | None = None,
    masks: MaskRegistry | None = None,
) -> DataUseContractRevision:
    # Keep the original consumer identity and JSON document common across persistence checks.
    return append_revision(
        world.db,
        world.contract.id,
        revision_type=revision_type,
        odcs_api_version="v3.1.0",
        odcs_document={"name": "Consumer request", "schema": [{"name": "orders"}]},
        policies=policies or AccessPolicies(),
        author=author or Author(user_id=world.requester.id),
        change_summary="Original request",
        parent_revision_id=parent_revision_id,
        masks=masks,
    )


def test_revision_json_parent_hash_and_historical_compatibility(world: World) -> None:
    # Legacy contracts require no synthetic historical ODCS document or approval evidence.
    assert world.contract.current_revision_id is None
    assert world.contract.effective_revision_id is None
    assert world.contract.implemented_revision_id is None
    assert all(row.decision_revision_id is None for row in world.contract.data_products)
    first = append(world)
    original_context = first.request_context
    second = append(world, revision_type="approval", parent_revision_id=first.id)
    world.db.expire_all()
    assert [first.revision_number, second.revision_number] == [1, 2]
    assert second.parent_revision is first
    assert second.content_hash != first.content_hash
    assert [first.odcs_document["version"], second.odcs_document["version"]] == [
        "1",
        "2",
    ]
    assert first.odcs_yaml and second.odcs_yaml
    assert second.request_context == original_context
    assert first.odcs_document["schema"] == [{"name": "orders"}]
    assert world.contract.current_revision_id == second.id
    assert world.contract.status == "proposed"
    assert first.submitted_at is not None
    assert first.created_at == first.updated_at
    # Legacy edits do not replace the original intent retained in immutable evidence.
    world.contract.purpose = "Changed legacy text"
    world.db.flush()
    assert first.request_context["purpose"] == "Assess risk"


def test_invalid_parent_requester_and_repeated_request(world: World) -> None:
    # A new chain begins with the actual consumer, then extends only its latest revision.
    with pytest.raises(ValueError, match="requester"):
        append(world, author=Author(user_id=world.owner.id))
    first = append(world)
    for parent in (None, 2147483647):
        with pytest.raises(ValueError, match="latest parent"):
            append(world, revision_type="addendum", parent_revision_id=parent)
    with pytest.raises(ValueError, match="latest parent"):
        append(world, parent_revision_id=first.id)
    other = DataUseContract(
        use_case_activity=UseCaseActivity(
            use_case=world.case,
            name="Other request activity",
            description="Use data in this scenario",
        ),
        requested_by=world.requester,
        purpose="Other",
        justification="Other",
        start_date=date(2026, 1, 1),
    )
    world.db.add(other)
    world.db.flush()
    # The composite database key rejects a cross-contract parent even through raw inserts.
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.execute(
            DataUseContractRevision.__table__.insert().values(
                data_use_contract_id=other.id,
                revision_number=1,
                parent_revision_id=first.id,
                revision_type="requested",
                revision_status="committed",
                odcs_api_version="v3.1.0",
                odcs_document={},
                addendums={},
                request_context={},
                change_summary="Invalid parent",
                created_by_user_id=world.requester.id,
                content_hash="0" * 64,
            )
        )
    for field in (
        "current_revision_id",
        "effective_revision_id",
        "implemented_revision_id",
    ):
        with pytest.raises(IntegrityError), world.db.begin_nested():
            world.db.execute(
                update(DataUseContract)
                .where(DataUseContract.id == other.id)
                .values({field: first.id})
            )


def test_immutable_history_and_json_database_constraints(world: World) -> None:
    # Mapped writes, bulk SQL, deletion, invalid JSON and requester reassignment all fail closed.
    revision = append(world)
    with pytest.raises(ValueError, match="immutable"), world.db.begin_nested():
        revision.change_summary = "Overwrite"
        world.db.flush()
    for sql in (
        "UPDATE data_use_contract_revision SET change_summary='Overwrite' WHERE id=:id",
        "DELETE FROM data_use_contract_revision WHERE id=:id",
        "UPDATE data_use_contract SET requested_by_user_id=:owner WHERE id=:contract",
        "DELETE FROM data_use_contract WHERE id=:contract",
    ):
        with pytest.raises(DBAPIError), world.db.begin_nested():
            world.db.connection().execute(
                text(sql),
                {
                    "id": revision.id,
                    "owner": world.owner.id,
                    "contract": world.contract.id,
                },
            )
    values = dict(
        data_use_contract_id=world.contract.id,
        revision_number=2,
        revision_type="amendment",
        revision_status="committed",
        odcs_api_version="v3.1.0",
        odcs_document={},
        addendums={},
        request_context={},
        change_summary="Invalid",
        created_by_user_id=world.requester.id,
        content_hash="0" * 64,
    )
    # Native JSON rejects malformed text on insertion, independently of Pydantic.
    with pytest.raises(DBAPIError), world.db.begin_nested():
        world.db.connection().execute(
            text(
                "INSERT INTO data_use_contract_revision (data_use_contract_id,revision_number,revision_type,revision_status,odcs_api_version,odcs_document,addendums,request_context,change_summary,created_by_user_id,content_hash) VALUES (:contract,2,'amendment','committed','v3','invalid','{}','{}','Invalid',:owner,:hash)"
            ),
            {"contract": world.contract.id, "owner": world.owner.id, "hash": "0" * 64},
        )
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.execute(
            DataUseContractRevision.__table__.insert().values(
                **{**values, "revision_number": 1}
            )
        )


class MaskParameters(BaseModel):
    # An approved policy accepts a bounded prefix length, never owner-supplied expressions.
    model_config = ConfigDict(extra="forbid")
    visible_prefix: int = Field(ge=0, le=4)


def test_asset_policy_validation_and_approval_fingerprint(world: World) -> None:
    # Create the actual mapping and containment joins used to attribute a column to this owner.
    db = world.db
    token = uuid4().hex
    table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
    column_type = db.scalar(select(AssetType).where(AssetType.code == "column"))
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    assert table_type and column_type and contains
    table = Asset(name=token, asset_type=table_type)
    column = Asset(name=f"{token}_column", asset_type=column_type)
    db.add_all([table, column])
    db.flush()
    db.add_all(
        [
            DataProductAsset(data_product_id=world.products[0].id, asset_id=table.id),
            AssetRelationship(
                source_asset_id=table.id,
                target_asset_id=column.id,
                relationship_type_id=contains.id,
            ),
        ]
    )
    db.flush()
    policies = AccessPolicies.model_validate(
        {
            "products": [
                {
                    "data_product_id": world.products[0].id,
                    "author": {"user_id": world.owner.id},
                    "reason": "Owner conditions",
                    "tables": [
                        {
                            "table_asset_id": table.id,
                            "columns": [
                                {
                                    "column_asset_id": column.id,
                                    "action": "mask",
                                    "mask": {
                                        "policy_id": "prefix",
                                        "version": "1",
                                        "parameters": {"visible_prefix": 2},
                                        "expected_output_type": "string",
                                        "scope": "Consumer output",
                                        "reason": "Confidential",
                                    },
                                }
                            ],
                            "row_filters": [
                                {
                                    "table_asset_id": table.id,
                                    "author": {"user_id": world.owner.id},
                                    "reason": "Limit region",
                                    "predicates": [
                                        {
                                            "column_asset_id": column.id,
                                            "operator": "eq",
                                            "parameter": "region",
                                        }
                                    ],
                                    "parameters": {"region": "NL"},
                                }
                            ],
                        }
                    ],
                }
            ]
        }
    )
    with pytest.raises(ValueError, match="approved strict"):
        append(world, policies=policies)
    for invalid in ("column", "product", "parameter"):
        bad = policies.model_copy(deep=True)
        if invalid == "column":
            bad.products[0].tables[0].row_filters[0].predicates[
                0
            ].column_asset_id = 2147483647
        elif invalid == "product":
            bad.products[0].data_product_id = world.products[1].id
        else:
            mask = bad.products[0].tables[0].columns[0].mask
            assert mask is not None
            mask.parameters = {"sql": "arbitrary expression"}
        with pytest.raises(ValueError):
            append(world, policies=bad, masks={("prefix", "1"): MaskParameters})
    first = append(world, policies=policies, masks={("prefix", "1"): MaskParameters})
    second = append(
        world,
        revision_type="approval",
        parent_revision_id=first.id,
        author=Author(user_id=world.owner.id),
        policies=policies,
        masks={("prefix", "1"): MaskParameters},
    )
    # Decision evidence must attach to the Product represented by this policy projection.
    approval = next(
        row
        for row in world.contract.data_products
        if row.data_product_id == world.products[0].id
    )
    approval.approval_status = "approved"
    approval.decision_actor_user_id = world.owner.id
    attach_decision_evidence(db, approval, second)
    db.expire_all()
    assert approval.decision_revision_id == second.id
    assert approval.approved_scope_hash == scope_hash(policies, world.products[0].id)
    assert AccessPolicies.model_validate(second.addendums) == policies
    with pytest.raises(ValueError, match="already attached"):
        attach_decision_evidence(db, approval, second)
    with pytest.raises(IntegrityError), db.begin_nested():
        # JSON authors are checked in the helper; stable revision actor FKs also protect raw writes.
        db.execute(
            DataUseContractRevision.__table__.insert().values(
                data_use_contract_id=world.contract.id,
                revision_number=3,
                revision_type="addendum",
                revision_status="committed",
                odcs_api_version="v3",
                odcs_document={},
                addendums={},
                request_context={},
                change_summary="Invalid actor",
                created_by_user_id=2147483647,
                content_hash="0" * 64,
            )
        )


def test_schema_matches_registered_revision_metadata() -> None:
    # Reflection catches missing columns, indexes, nullability and composite foreign keys after migration.
    with engine.connect() as connection:
        differences = compare_metadata(
            MigrationContext.configure(connection), Base.metadata
        )
    assert not [
        difference
        for difference in differences
        if "data_use_contract" in str(difference)
    ]
    assert list(DataUseContractRevision.__table__.c.keys())[-2:] == [
        "created_at",
        "updated_at",
    ]
    assert len(inspect(engine).get_foreign_keys("data_use_contract_revision")) == 4


@pytest.mark.skipif(
    os.environ.get("RUN_DUC_REVISION_CONCURRENCY_TEST") != "1"
    or not (engine.url.database or "").endswith("_duc_concurrency_test"),
    reason="requires a dedicated _duc_concurrency_test database and RUN_DUC_REVISION_CONCURRENCY_TEST=1",
)
def test_concurrent_revision_allocation_uses_contract_lock() -> None:
    # This committed scenario remains as historical evidence only in the disposable test database.
    key = uuid4().hex
    with Session(engine) as db:
        user = User(username=key, password="unused", email="concurrent@example.test")
        db.add(user)
        db.flush()
        domain = Domain(name=key, description="", functional_owner_id=user.id)
        db.add(domain)
        db.flush()
        case = UseCase(
            name=key,
            description="",
            business_objective="Test",
            type="offensive",
            domain_id=domain.id,
            use_case_owner_id=user.id,
        )
        db.add(case)
        db.flush()
        contract = DataUseContract(
            use_case_activity=UseCaseActivity(
                use_case=case,
                name="Test activity",
                description="Use data in this scenario",
            ),
            requested_by=user,
            purpose="Concurrent request",
            justification="Test allocation",
            start_date=date(2026, 1, 1),
        )
        db.add(contract)
        db.flush()
        author = Author(user_id=user.id)
        first = append_revision(
            db,
            contract.id,
            revision_type="requested",
            odcs_api_version="v3",
            odcs_document={},
            policies=AccessPolicies(),
            author=author,
            change_summary="Original",
        )
        contract_id, first_id = contract.id, first.id
        db.commit()
    barrier = Barrier(2)

    def worker() -> int:
        # Each worker owns its Session and obtains the contract lock before selecting the latest parent.
        with Session(engine) as db:
            barrier.wait(timeout=10)
            try:
                row = append_revision(
                    db,
                    contract_id,
                    revision_type="addendum",
                    parent_revision_id=first_id,
                    odcs_api_version="v3",
                    odcs_document={},
                    policies=AccessPolicies(),
                    author=author,
                    change_summary="Concurrent addendum",
                )
            except ValueError as error:
                # A stale parent is explicit: retry against the latest evidence while holding the acquired lock.
                assert "latest parent" in str(error)
                parent = db.scalar(
                    select(DataUseContractRevision)
                    .where(DataUseContractRevision.data_use_contract_id == contract_id)
                    .order_by(DataUseContractRevision.revision_number.desc())
                    .with_for_update()
                    .limit(1)
                )
                assert parent is not None
                row = append_revision(
                    db,
                    contract_id,
                    revision_type="addendum",
                    parent_revision_id=parent.id,
                    odcs_api_version="v3",
                    odcs_document={},
                    policies=AccessPolicies(),
                    author=author,
                    change_summary="Retried concurrent addendum",
                )
            number = row.revision_number
            db.commit()
            return number

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: worker(), range(2))) == [2, 3]
    with Session(engine) as db:
        rows = list(
            db.scalars(
                select(DataUseContractRevision)
                .where(DataUseContractRevision.data_use_contract_id == contract_id)
                .order_by(DataUseContractRevision.revision_number)
            )
        )
        assert [row.parent_revision_id for row in rows] == [None, first_id, rows[1].id]


def test_stable_agent_request_identity_and_transaction_rollback(world: World) -> None:
    # Credential rotation does not change the agent's consumer identity on the original request.
    db = world.db
    agent = ExternalAgent(
        name="Requester agent",
        description="Stable consumer identity",
        domain_id=world.case.domain_id,
    )
    db.add(agent)
    db.flush()
    contract = DataUseContract(
        use_case_activity=UseCaseActivity(
            use_case=world.case,
            name="Agent request activity",
            description="Use data in this scenario",
        ),
        requested_by_agent_id=agent.id,
        purpose="Agent request",
        justification="Governed use",
        start_date=date(2026, 1, 1),
    )
    db.add(contract)
    db.flush()
    for _ in range(2):
        savepoint = db.begin_nested()
        row = append_revision(
            db,
            contract.id,
            revision_type="requested",
            odcs_api_version="v3",
            odcs_document={},
            policies=AccessPolicies(),
            author=Author(agent_id=agent.id),
            change_summary="Original agent request",
        )
        assert row.revision_number == 1
        assert row.created_by_user_id is None
        assert row.created_by_agent_id == agent.id
        savepoint.rollback()
        assert (
            db.scalar(
                select(DataUseContractRevision.id).where(
                    DataUseContractRevision.data_use_contract_id == contract.id
                )
            )
            is None
        )
        db.refresh(contract)
        assert contract.current_revision_id is None
