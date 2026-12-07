"""Build and persist the complete original consumer request, without owner decisions or provisioning."""

from uuid import UUID

from fastapi import HTTPException
from pydantic import JsonValue, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.authorization.principal import Principal
from app.classifications.definitions import ClassificationTargetType
from app.data_use_contracts.models import DataUseContract, DataUseContractRevision
from app.data_use_contracts.native_types import column_metadata
from app.data_use_contracts.odcs_extension import (
    ASSET_PROPERTY,
    SCOPE_PROPERTY,
    AssetIdentity,
    ContractScope,
    custom_property,
    effective_access,
)
from app.data_use_contracts.odcs_validation import SUPPORTED_VERSION
from app.data_use_contracts.physical_locations import (
    PhysicalLocation,
    resolve_location,
    validate_column_location,
)
from app.data_use_contracts.policies import AccessPolicies, Author
from app.data_use_contracts.policy_validation import (
    build_snapshot,
    stored_policies,
    validate_policy_document,
)
from app.data_use_contracts.policy_validation_errors import invalid
from app.data_use_contracts.request_risk import calculate_request_risk
from app.data_use_contracts.requested_scope import effective_codes, requested_tables
from app.data_use_contracts.revision_runtime import get_revision_runtime
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    ClassificationCode,
    ColumnBinding,
    ColumnPolicy,
    MaskingPolicyOption,
    ProposedRevision,
    TableBinding,
)
from app.data_use_contracts.revisions import append_revision, canonical_hash
from app.data_use_contracts.schemas import RequestScopePreview, ReviewedRequestScope
from app.data_use_contracts.semantic_validation import validate_marketplace_extension
from app.users.model import User


def server(location: PhysicalLocation) -> dict[str, JsonValue]:
    # Source-system references describe catalogue context; missing private host/port settings are never fabricated.
    result: dict[str, JsonValue] = {
        "server": location.server_reference,
        "type": "databricks"
        if location.source_type == "databricks_unity_catalog"
        else "custom",
        "customProperties": [
            custom_property(
                "sourceIdentity",
                {
                    "source_system_id": location.source_system_id,
                    "source_system_code": location.source_system_code,
                    "source_type": location.source_type,
                },
            )
        ],
    }
    if location.catalog is not None:
        result.update(catalog=location.catalog, schema=location.schema_name)
    if location.environment is not None:
        result["environment"] = location.environment
    return result


def generate_initial_document(
    db: Session, contract: DataUseContract
) -> ProposedRevision:
    # Requestable scope comes from Product mappings and real hierarchy, independently of all later approval decisions.
    product_ids = {approval.data_product_id for approval in contract.data_products}
    tables = requested_tables(db, product_ids)
    codes = effective_codes(
        db, {asset.id for table in tables for asset in (table.table, *table.columns)}
    )
    bindings, objects, decisions = [], [], []
    servers: dict[str, dict[str, JsonValue]] = {}
    for selected in tables:
        table = selected.table
        if table.source_system is None:
            raise invalid(
                "PHYSICAL_LOCATION",
                f"assets/{table.id}",
                "Requested table requires an existing Source System",
            )
        location = resolve_location(table, table.source_system)
        table_identity = AssetIdentity(
            data_product_id=selected.data_product_id,
            table_asset_id=table.id,
            classification_code=codes[table.id],
            location=location,
        )
        column_bindings, properties = [], []
        for column in selected.columns:
            column_location = resolve_location(column, table.source_system)
            validate_column_location(column_location, location)
            native, logical, nullable = column_metadata(db, column)
            identity = AssetIdentity(
                data_product_id=selected.data_product_id,
                table_asset_id=table.id,
                column_asset_id=column.id,
                classification_code=codes[column.id],
                location=column_location,
            )
            value: dict[str, JsonValue] = {
                "id": f"column-{column.id}",
                "name": column_location.column,
                "physicalName": column_location.column,
                "logicalType": logical,
                "physicalType": native,
                "classification": codes[column.id],
                "customProperties": [
                    custom_property(ASSET_PROPERTY, identity.model_dump(mode="json"))
                ],
            }
            if column.description is not None:
                value["description"] = column.description
            if nullable is not None:
                value["required"] = not nullable
            if column.display_name:
                value["businessName"] = column.display_name
            properties.append(value)
            column_bindings.append(
                ColumnBinding(
                    column_asset_id=column.id,
                    odcs_property_id=f"column-{column.id}",
                    canonical_location=column_location.canonical_uri,
                    classification_code=codes[column.id],
                )
            )
            decisions.append(
                ColumnPolicy(
                    data_product_id=selected.data_product_id,
                    table_asset_id=table.id,
                    column_asset_id=column.id,
                    action="include",
                    reason="Requested by the consumer",
                )
            )
        object_id = f"product-{selected.data_product_id}-table-{table.id}"
        value = {
            "id": object_id,
            "name": f"product-{selected.data_product_id}:{table.source_system.code}:{location.physical_name}",
            "businessName": table.display_name or table.name,
            "physicalName": location.physical_name,
            "physicalType": table.asset_type.code,
            "logicalType": "object",
            "properties": properties,
            "customProperties": [
                custom_property(ASSET_PROPERTY, table_identity.model_dump(mode="json"))
            ],
        }
        if table.description is not None:
            value["description"] = table.description
        objects.append(value)
        bindings.append(
            TableBinding(
                data_product_id=selected.data_product_id,
                table_asset_id=table.id,
                odcs_object_id=object_id,
                canonical_location=location.canonical_uri,
                classification_code=codes[table.id],
                columns=column_bindings,
            )
        )
        servers[location.server_reference] = server(location)
    policies = AccessPolicyDocument(target="source_system", columns=decisions)
    extension = ContractScope(
        data_use_contract_id=contract.id,
        use_case_activity_id=contract.use_case_activity_id,
        data_product_ids=sorted(product_ids),
        policies=policies,
        effective_access=effective_access(policies),
    )
    document: dict[str, JsonValue] = {
        "apiVersion": SUPPORTED_VERSION,
        "kind": "DataContract",
        "id": f"urn:marketplace:data-use-contract:{contract.id}",
        "name": f"Data Use Contract {contract.id}",
        "version": "1",
        "status": "proposed",
        "description": {"purpose": contract.purpose, "usage": contract.justification},
        "schema": objects,
        "servers": [servers[key] for key in sorted(servers)],
        "customProperties": [
            custom_property(SCOPE_PROPERTY, extension.model_dump(mode="json"))
        ],
    }
    try:
        return ProposedRevision(
            expected_revision_id=None,
            odcs_api_version="v3.2.0",
            odcs_document=document,
            bindings=bindings,
            policies=policies,
            change_summary="Original consumer request",
        )
    except ValidationError:
        raise invalid(
            "GENERATED_SCOPE",
            "data_product_ids",
            "Requested scope exceeds the supported validated ODCS contract limits",
        ) from None


def product_classifications(
    db: Session, contract: DataUseContract
) -> dict[int, ClassificationCode]:
    # Product classifications cover outputs without a more specific classification.
    return effective_codes(
        db,
        {approval.data_product_id for approval in contract.data_products},
        ClassificationTargetType.DATA_PRODUCT,
    )


def request_scope_fingerprint(
    proposal: ProposedRevision, product_codes: dict[int, ClassificationCode]
) -> str:
    # Include the displayed labels, shapes, classifications and physical identities in the review token.
    return canonical_hash(
        {
            "bindings": [
                binding.model_dump(mode="json") for binding in proposal.bindings
            ],
            "schema": proposal.odcs_document.get("schema"),
            "product_classifications": {
                str(key): value for key, value in product_codes.items()
            },
        }
    )


def preview_initial_scope(
    db: Session, contract: DataUseContract
) -> RequestScopePreview:
    # The draft contract is never added to the session and only its table metadata leaves this endpoint.
    proposal = generate_initial_document(db, contract)
    runtime = get_revision_runtime()
    product_codes = product_classifications(db, contract)
    return RequestScopePreview(
        fingerprint=request_scope_fingerprint(proposal, product_codes),
        product_classifications=product_codes,
        odcs_document={"schema": proposal.odcs_document["schema"]},
        bindings=proposal.bindings,
        policies=proposal.policies,
        masking_catalog=[
            MaskingPolicyOption(
                policy_id=policy_id,
                version=version,
                output_type=definition.output_type,
                parameter_schema=definition.parameters.model_json_schema(),
            )
            for (policy_id, version), definition in sorted(runtime.masks.items())
        ],
    )


def apply_reviewed_scope(
    proposal: ProposedRevision,
    reviewed: ReviewedRequestScope,
    contract: DataUseContract,
    product_codes: dict[int, ClassificationCode],
) -> None:
    # Rebuild the authoritative scope, then validate the submitted decisions against that exact projection.
    if reviewed.fingerprint != request_scope_fingerprint(proposal, product_codes):
        raise HTTPException(
            409,
            "The available tables or columns changed. Return to selection and review the request again.",
        )
    supplied = reviewed.policies
    expected = {
        (c.data_product_id, c.table_asset_id, c.column_asset_id)
        for c in proposal.policies.columns
    }
    actual = {
        (c.data_product_id, c.table_asset_id, c.column_asset_id)
        for c in supplied.columns
    }
    if actual != expected or supplied.target != "source_system":
        raise invalid(
            "REQUEST_SCOPE",
            "reviewed_scope",
            "Review every requested table and column using the Source System profile",
        )
    output = effective_access(supplied)
    product_ids = {approval.data_product_id for approval in contract.data_products}
    if {item.data_product_id for item in output} != product_ids:
        raise invalid(
            "REQUEST_SCOPE",
            "reviewed_scope",
            "Keep at least one output column for each Data Product, or remove that Product from the request",
        )
    proposal.policies = supplied


def persist_initial_revision(
    db: Session,
    contract: DataUseContract,
    actor: Principal,
    *,
    submission_key: UUID | None = None,
    submission_payload: JsonValue = None,
    reviewed_scope: ReviewedRequestScope | None = None,
) -> DataUseContractRevision:
    # The caller owns the transaction: contract, owner assignments, initial evidence and current pointer commit together.
    author = (
        Author(user_id=actor.id)
        if isinstance(actor, User)
        else Author(agent_id=actor.agent_id)
    )
    if (author.user_id, author.agent_id) != (
        contract.requested_by_user_id,
        contract.requested_by_agent_id,
    ):
        raise HTTPException(
            403, "Only the original requester can capture initial consumer intent"
        )
    existing = db.scalar(
        select(DataUseContractRevision)
        .where(DataUseContractRevision.data_use_contract_id == contract.id)
        .order_by(DataUseContractRevision.revision_number)
        .with_for_update()
    )
    if existing is not None:
        return existing
    proposal = generate_initial_document(db, contract)
    product_codes = product_classifications(db, contract)
    if reviewed_scope is not None:
        apply_reviewed_scope(proposal, reviewed_scope, contract, product_codes)
    runtime = get_revision_runtime()
    assert runtime.validator is not None
    snapshot = build_snapshot(db, actor, proposal)
    previews = validate_policy_document(
        db, contract, proposal.policies, actor, runtime.parameter_schemas
    )
    if reviewed_scope is not None:
        # Revision 1 carries both the full descriptive schema and the reviewed effective allowlist.
        extension = ContractScope(
            data_use_contract_id=contract.id,
            use_case_activity_id=contract.use_case_activity_id,
            data_product_ids=sorted(
                approval.data_product_id for approval in contract.data_products
            ),
            policies=proposal.policies,
            effective_access=effective_access(proposal.policies),
            filter_previews=previews,
        )
        proposal.odcs_document["customProperties"] = [
            custom_property(SCOPE_PROPERTY, extension.model_dump(mode="json"))
        ]
    errors = runtime.validator.validate(
        proposal.odcs_document, proposal.odcs_api_version
    )
    if errors:
        raise HTTPException(422, detail=[error.model_dump() for error in errors])
    validate_marketplace_extension(db, contract, proposal, previews)
    # Persist the server assessment only after the submitted projection and masks pass validation.
    contract.request_risk = calculate_request_risk(
        proposal.bindings, proposal.policies, product_codes
    )
    policies = stored_policies(
        proposal.policies,
        author,
        proposal.change_summary,
        AccessPolicies(),
        {p.data_product_id for p in contract.data_products},
        snapshot.tables,
    )
    reference, digest = runtime.validator.pin_for(proposal.odcs_api_version)
    metadata: dict[str, JsonValue] = {
        "validation": {
            "valid": True,
            "official_status": "valid",
            "marketplace_status": "valid",
            "schema_reference": reference,
            "schema_sha256": digest,
        },
        "scope_snapshot": snapshot.model_dump(mode="json"),
        "bindings": [binding.model_dump(mode="json") for binding in proposal.bindings],
    }
    if submission_key is not None:
        metadata.update(
            submission_key=str(submission_key),
            submission_payload_hash=canonical_hash(submission_payload),
        )
    return append_revision(
        db,
        contract.id,
        revision_type="requested",
        revision_status="committed",
        odcs_api_version=proposal.odcs_api_version,
        odcs_document=proposal.odcs_document,
        policies=policies,
        author=author,
        change_summary=proposal.change_summary,
        masks=runtime.parameter_schemas,
        request_metadata=metadata,
    )
