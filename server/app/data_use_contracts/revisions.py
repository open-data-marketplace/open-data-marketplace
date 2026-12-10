"""Transactional revision persistence, without approval or provisioning workflows."""

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime

import yaml
from fastapi import HTTPException
from pydantic import BaseModel, JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.data_products.model import DataProduct, DataProductAsset
from app.data_use_contracts.filter_predicates import comparisons
from app.data_use_contracts.models import (
    DataUseContract,
    DataUseContractDataProduct,
    DataUseContractRevision,
)
from app.data_use_contracts.models.revision import RevisionStatus, RevisionType
from app.data_use_contracts.odcs_metadata import shared_document_properties
from app.data_use_contracts.policies import AccessPolicies, Author
from app.external_agents.model import ExternalAgent
from app.users.model import User

MaskRegistry = Mapping[tuple[str, str], type[BaseModel]]


def canonical_hash(value: JsonValue) -> str:
    # Sorted object keys and compact UTF-8 are stable across JSON storage round trips.
    encoded = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def scope_hash(policies: AccessPolicies, data_product_id: int) -> str:
    # Each owner signs only their projection, restrictions and applicable common conditions.
    product = next(
        (p for p in policies.products if p.data_product_id == data_product_id), None
    )
    if product is None:
        raise ValueError("Revision has no scope for this product")
    return canonical_hash(
        {
            "schema_version": policies.schema_version,
            "shared_conditions": list(policies.shared_conditions),
            "product": product.model_dump(mode="json"),
        }
    )


def _validate_author(db: Session, author: Author) -> None:
    # Historical evidence always attributes a real stable identity, never a token issuer.
    model, identity = (
        (User, author.user_id)
        if author.user_id is not None
        else (ExternalAgent, author.agent_id)
    )
    if db.get(model, identity) is None:
        raise ValueError("Unknown revision author")


def accountable_product_ids(db: Session, asset_id: int) -> set[int]:
    """Trace explicit product mappings through contains ancestors; ambiguity is retained."""
    frontier, visited, products = {asset_id}, set(), set()
    while frontier:
        # Collect every explicit mapping rather than assuming an Asset owner is a Product owner.
        products.update(
            db.scalars(
                select(DataProductAsset.data_product_id).where(
                    DataProductAsset.asset_id.in_(frontier)
                )
            )
        )
        visited.update(frontier)
        frontier = (
            set(
                db.scalars(
                    select(AssetRelationship.source_asset_id)
                    .join(AssetRelationshipType)
                    .where(
                        AssetRelationship.target_asset_id.in_(frontier),
                        AssetRelationshipType.code == "contains",
                    )
                )
            )
            - visited
        )
    return products


def asset_belongs_to_product(db: Session, asset_id: int, product_id: int) -> bool:
    # Shared physical Assets retain distinct requested Product scopes; unrelated families never confer authority.
    assigned = accountable_product_ids(db, asset_id)
    if product_id not in assigned:
        return False
    if assigned == {product_id}:
        return True
    families = set(
        db.scalars(select(DataProduct.family_id).where(DataProduct.id.in_(assigned)))
    )
    return len(families) == 1


def _descendants(db: Session, table_id: int) -> set[int]:
    # Both tables and views may contain columns; visited IDs terminate malformed catalogue cycles.
    frontier, visited = {table_id}, {table_id}
    while frontier:
        frontier = (
            set(
                db.scalars(
                    select(AssetRelationship.target_asset_id)
                    .join(AssetRelationshipType)
                    .where(
                        AssetRelationship.source_asset_id.in_(frontier),
                        AssetRelationshipType.code == "contains",
                    )
                )
            )
            - visited
        )
        visited.update(frontier)
    return visited - {table_id}


def table_belongs_to_product(
    db: Session, table_id: int, product_id: int, column_ids: set[int]
) -> bool:
    # Explicit column projections can identify Product scope when the shared physical table has no Product mapping.
    assigned = accountable_product_ids(db, table_id)
    return asset_belongs_to_product(db, table_id, product_id) or (
        not assigned
        and bool(column_ids)
        and all(
            asset_belongs_to_product(db, column_id, product_id)
            for column_id in column_ids
        )
    )


def _validate_policies(
    db: Session,
    contract: DataUseContract,
    policies: AccessPolicies,
    masks: MaskRegistry,
) -> None:
    # Catalogue identity checks bind the reviewed JSON to actual tables, columns and contract products.
    included = set(
        db.scalars(
            select(DataUseContractDataProduct.data_product_id).where(
                DataUseContractDataProduct.data_use_contract_id == contract.id
            )
        )
    )
    for product in policies.products:
        if product.data_product_id not in included:
            raise ValueError("Policy product is outside this contract")
        _validate_author(db, product.author)
        for table in product.tables:
            asset = db.get(Asset, table.table_asset_id)
            if asset is None or asset.asset_type.code not in {"table", "view"}:
                raise ValueError("Policy requires a stable table or view asset")
            # Only columns reached through the real typed containment graph belong to this table.
            descendants = _descendants(db, asset.id)
            columns = {c.column_asset_id for c in table.columns}
            for row in table.row_filters:
                _validate_author(db, row.author)
                columns.update(p.column_asset_id for p in row.predicates)
                if row.expression is not None:
                    columns.update(
                        p.column_asset_id for p in comparisons(row.expression)
                    )
            if not table_belongs_to_product(
                db, asset.id, product.data_product_id, columns
            ):
                raise ValueError("Table has missing or ambiguous accountable product")
            for column_id in columns:
                column = db.get(Asset, column_id)
                if (
                    column is None
                    or column.asset_type.code != "column"
                    or column_id not in descendants
                ):
                    raise ValueError("Column does not belong to the policy table")
                if not asset_belongs_to_product(db, column_id, product.data_product_id):
                    raise ValueError("Column has ambiguous accountable product")
            for column_policy in table.columns:
                if column_policy.mask is None:
                    continue
                mask = column_policy.mask
                parameter_schema = masks.get((mask.policy_id, mask.version))
                if (
                    parameter_schema is None
                    or parameter_schema.model_config.get("extra") != "forbid"
                ):
                    raise ValueError(
                        "Masking policy/version requires an approved strict parameter schema"
                    )
                mask.parameters = parameter_schema.model_validate(
                    mask.parameters
                ).model_dump(mode="json")


def append_revision(
    db: Session,
    contract_id: int,
    *,
    revision_type: RevisionType,
    odcs_api_version: str,
    odcs_document: dict[str, JsonValue],
    policies: AccessPolicies,
    author: Author,
    change_summary: str,
    parent_revision_id: int | None = None,
    revision_status: RevisionStatus = "committed",
    masks: MaskRegistry | None = None,
    request_metadata: dict[str, JsonValue] | None = None,
    allow_consumer_amendment: bool = False,
) -> DataUseContractRevision:
    """Append within the caller's transaction; caller owns authorization and commit/rollback."""
    # All writers serialize on the durable contract row, including the first revision.
    contract = db.scalar(
        select(DataUseContract)
        .where(DataUseContract.id == contract_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if contract is None:
        raise ValueError("Unknown Data Use Contract")
    latest = db.scalar(
        select(DataUseContractRevision)
        .where(DataUseContractRevision.data_use_contract_id == contract_id)
        .order_by(DataUseContractRevision.revision_number.desc())
        .limit(1)
        .with_for_update()
    )
    _validate_author(db, author)
    if latest is None:
        if revision_type != "requested" or parent_revision_id is not None:
            raise ValueError(
                "First revision must preserve the consumer request without a parent"
            )
        if (author.user_id, author.agent_id) != (
            contract.requested_by_user_id,
            contract.requested_by_agent_id,
        ):
            raise ValueError(
                "Original request author must match the contract requester"
            )
    elif parent_revision_id != latest.id or (
        revision_type == "requested"
        and not (
            allow_consumer_amendment
            and contract.effective_revision_id is not None
            and (author.user_id, author.agent_id)
            == (contract.requested_by_user_id, contract.requested_by_agent_id)
        )
    ):
        raise ValueError(
            "Revision must refer to the latest parent in the same contract"
        )
    if not odcs_api_version.strip() or not change_summary.strip():
        raise ValueError("ODCS version and change summary are required")
    # The declaration's public version follows the immutable revision, independent of Data Product semantic versions.
    number = 1 if latest is None else latest.revision_number + 1
    document = json.loads(json.dumps(odcs_document, allow_nan=False))
    document["version"] = str(number)
    document["status"] = (
        "active"
        if revision_status == "approved"
        else "draft"
        if revision_status == "draft"
        else "rejected"
        if revision_type == "rejection" or contract.status == "rejected"
        else "proposed"
    )
    # Validate the actual stored declaration after server-owned metadata is finalized, not only the incoming proposal.
    validation = request_metadata.get("validation") if request_metadata else None
    if isinstance(validation, dict) and validation.get("valid") is True:
        from app.data_use_contracts.revision_runtime import get_revision_runtime

        validator = get_revision_runtime().validator
        if validator is None:
            raise HTTPException(503, "Official ODCS validation is unavailable")
        errors = validator.validate(document, odcs_api_version)
        if errors:
            raise HTTPException(422, detail=[error.model_dump() for error in errors])
    # Copy reviewed input before parameter validation so caller-owned objects are never changed.
    policies = AccessPolicies.model_validate(policies.model_dump(mode="json"))
    _validate_policies(db, contract, policies, masks or {})
    addendums = policies.model_dump(mode="json")
    content: dict[str, JsonValue] = {
        "odcs_api_version": odcs_api_version,
        "odcs_document": document,
        "addendums": addendums,
    }
    digest = canonical_hash(content)
    now = datetime.now(UTC).replace(tzinfo=None)
    # Request receipts are specific to this event; never inherit another event's idempotency key.
    context: dict[str, JsonValue] = json.loads(
        json.dumps(
            latest.request_context
            if latest is not None
            else {
                "use_case_id": contract.use_case_id,
                "use_case_activity_id": contract.use_case_activity_id,
                "purpose": contract.purpose,
                "justification": contract.justification,
                "start_date": contract.start_date.isoformat(),
                "end_date": contract.end_date.isoformat()
                if contract.end_date
                else None,
                "requested_by_user_id": contract.requested_by_user_id,
                "requested_by_agent_id": contract.requested_by_agent_id,
                "products": [
                    {
                        "data_product_id": row.data_product_id,
                        "data_product_owner_id": row.data_product_owner_id,
                    }
                    for row in contract.data_products
                ],
            }
        )
    )
    context.pop("revision_request", None)
    if request_metadata is not None:
        # Keep the serialized scope coherent with the final declaration while retaining the caller's retry receipt.
        metadata = json.loads(json.dumps(request_metadata, allow_nan=False))
        captured_scope = metadata.get("scope_snapshot")
        if isinstance(captured_scope, dict):
            captured_scope["document_properties"] = shared_document_properties(document)
        context["revision_request"] = metadata
    revision = DataUseContractRevision(
        data_use_contract_id=contract.id,
        revision_number=number,
        parent_revision_id=parent_revision_id,
        revision_type=revision_type,
        revision_status=revision_status,
        odcs_api_version=odcs_api_version,
        odcs_document=document,
        # A revision rebuilt from JSONB must serialize in the same order as the initial request.
        odcs_yaml=yaml.safe_dump(document, allow_unicode=True, sort_keys=True),
        request_context=context,
        addendums=addendums,
        change_summary=change_summary,
        created_by_user_id=author.user_id,
        created_by_agent_id=author.agent_id,
        submitted_at=None if revision_status == "draft" else now,
        approved_at=now if revision_status == "approved" else None,
        content_hash=digest,
    )
    db.add(revision)
    db.flush()
    contract.current_revision_id = revision.id
    db.flush()
    return revision


def attach_decision_evidence(
    db: Session, approval: DataUseContractDataProduct, revision: DataUseContractRevision
) -> None:
    """Attach evidence to an already recorded decision; this helper makes no approval decision."""
    # Lock the recorded approval so parallel evidence attachments cannot overwrite one another.
    locked = db.scalar(
        select(DataUseContractDataProduct)
        .where(DataUseContractDataProduct.id == approval.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise ValueError("Unknown product approval")
    approval = locked
    # Existing owner decision workflows remain authoritative for actor, status and decision time.
    if approval.approval_status == "pending" or revision.revision_type not in {
        "approval",
        "rejection",
    }:
        raise ValueError(
            "Evidence requires a recorded owner decision and matching revision event"
        )
    expected = "approval" if approval.approval_status == "approved" else "rejection"
    if (
        revision.data_use_contract_id != approval.data_use_contract_id
        or revision.revision_type != expected
        or revision.submitted_at is None
    ):
        raise ValueError("Decision evidence must be committed to the same contract")
    if revision.created_by_user_id != approval.decision_actor_user_id:
        raise ValueError(
            "Decision evidence author must match the recorded decision actor"
        )
    if approval.decision_revision_id is not None:
        raise ValueError("Decision evidence is already attached")
    policies = AccessPolicies.model_validate(revision.addendums)
    fingerprint = (
        scope_hash(policies, approval.data_product_id)
        if expected == "approval"
        else None
    )
    approval.decision_revision_id = revision.id
    approval.approved_scope_hash = fingerprint
    db.flush()
