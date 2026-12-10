"""Assess the sensitivity of the requested output after access decisions."""

from app.data_use_contracts.odcs_extension import effective_access, included_bundle_keys
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    BundleBinding,
    ClassificationCode,
    TableBinding,
)
from app.data_use_contracts.status import RequestRiskLevel

SENSITIVE_CLASSIFICATIONS = {"CONFIDENTIAL", "HIGHLY_CONFIDENTIAL"}


def calculate_request_risk(
    bindings: list[TableBinding],
    policies: AccessPolicyDocument,
    product_codes: dict[int, ClassificationCode],
    bundles: list[BundleBinding] | None = None,
) -> RequestRiskLevel:
    # Only output columns contribute exposure. Filters change row volume, not sensitivity.
    classifications = {
        (table.data_product_id, table.table_asset_id, column.column_asset_id): next(
            (
                code
                for code in (
                    column.classification_code,
                    table.classification_code,
                    product_codes.get(table.data_product_id, "UNCLASSIFIED"),
                )
                if code != "UNCLASSIFIED"
            ),
            "UNCLASSIFIED",
        )
        for table in bindings
        for column in table.columns
    }
    decisions = {
        (column.data_product_id, column.table_asset_id, column.column_asset_id): column
        for column in policies.columns
    }

    # Only the approved full-redaction policy removes all exposure to the input value.
    output = effective_access(policies)
    level: RequestRiskLevel = "low" if output else "medium"
    for table in output:
        for column_id in table.column_asset_ids:
            key = (table.data_product_id, table.table_asset_id, column_id)
            decision = decisions[key]
            if decision.action == "mask" and (
                decision.masking_policy_id,
                decision.masking_policy_version,
            ) == ("redact", "1"):
                continue
            code = classifications.get(key, "UNCLASSIFIED")
            if code in SENSITIVE_CLASSIFICATIONS:
                if decision.action != "mask":
                    return "high"
                level = "medium"
            elif code == "UNCLASSIFIED":
                level = "medium"
    included = included_bundle_keys(policies)
    for bundle in bundles or []:
        if (bundle.data_product_id, bundle.bundle_asset_id) not in included:
            continue
        code = bundle.classification_code
        if code == "UNCLASSIFIED":
            code = product_codes.get(bundle.data_product_id, "UNCLASSIFIED")
        if code in SENSITIVE_CLASSIFICATIONS:
            return "high"
        if code in {"UNCLASSIFIED", "INTERNAL"}:
            level = "medium"
    return level
