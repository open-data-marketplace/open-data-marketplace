"""Reviewed application API capabilities shared by settings and API documentation."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class ApplicationApiOperation(BaseModel):
    # Operations identify supported HTTP contracts, never confer authority by themselves.
    method: str
    path: str


class ApplicationApiPermission(BaseModel):
    # Unsupported capabilities are visible for planning but cannot be granted.
    model_config = ConfigDict(frozen=True)
    code: str
    label: str
    description: str
    action: Literal["read", "write", "publish"]
    available: bool
    requires: list[str]
    operations: list[ApplicationApiOperation]


class ApplicationApiPermissionGroup(BaseModel):
    # Business-area labels are identical in registration and developer documentation.
    code: str
    label: str
    permissions: list[ApplicationApiPermission]


def permission(
    code: str,
    label: str,
    description: str,
    action: Literal["read", "write", "publish"],
    *operations: tuple[str, str],
    requires: tuple[str, ...] = (),
    available: bool = True,
) -> ApplicationApiPermission:
    # Keep every grant tied to reviewed operations and its business restrictions.
    return ApplicationApiPermission(
        code=code,
        label=label,
        description=description,
        action=action,
        requires=list(requires),
        available=available,
        operations=[
            ApplicationApiOperation(method=method, path=path)
            for method, path in operations
        ],
    )


PERMISSION_GROUPS = [
    ApplicationApiPermissionGroup(
        code="assets",
        label="Assets",
        permissions=[
            permission(
                "asset_read",
                "Read Assets",
                "Read retained Asset metadata and compact Product usage in this Data Domain.",
                "read",
                ("GET", "/application/assets"),
                ("GET", "/application/assets/{asset_id}"),
            ),
            permission(
                "asset_relationship_read",
                "Read Asset relationships",
                "Read direct typed relationships whose two Assets are readable in this exact Data Domain.",
                "read",
                ("GET", "/application/assets/{asset_id}/relationships"),
                requires=("asset_read",),
            ),
            permission(
                "asset_metadata_write",
                "Update Asset descriptions",
                "Set or clear descriptions on readable Assets in this Data Domain. No ownership or technical metadata authority.",
                "write",
                ("PATCH", "/application/assets/{asset_id}/description"),
                requires=("asset_read",),
            ),
            permission(
                "asset_ownership_write",
                "Assign Asset Data Owners",
                "Assign, replace or clear an explicit human Data Owner within this Data Domain. Clearing restores normal inheritance.",
                "write",
                ("PATCH", "/application/assets/{asset_id}/ownership"),
                requires=("asset_read",),
            ),
        ],
    ),
    ApplicationApiPermissionGroup(
        code="products",
        label="Data Products",
        permissions=[
            permission(
                "data_product_get",
                "Read Data Products",
                "Discover published Products and read Product details in this Data Domain.",
                "read",
                ("GET", "/application/data-products"),
                ("GET", "/application/data-products/{product_id}"),
            ),
            permission(
                "data_product_list_releases",
                "List Product releases",
                "Read immutable release history for Products in this Data Domain.",
                "read",
                ("GET", "/data-products/{product_id}/releases"),
            ),
            permission(
                "data_product_get_release",
                "Read Product releases",
                "Read immutable release details and declarations.",
                "read",
                ("GET", "/data-products/{product_id}/releases/{version}"),
                ("GET", "/data-products/{product_id}/releases/{version}/yaml"),
            ),
            permission(
                "data_product_publish.nominate_owner",
                "Nominate a Product Owner",
                "Nominate an enabled human; their ownership acknowledgement remains required.",
                "write",
            ),
            permission(
                "data_product_create_publication_draft",
                "Create Product drafts",
                "Stage an independent Product proposal. Publication is separately granted.",
                "write",
                ("POST", "/application/data-products"),
                ("POST", "/data-product-publication-drafts"),
                requires=("data_product_get", "data_product_publish.nominate_owner"),
            ),
            permission(
                "data_product_validate_publication",
                "Validate Product declarations",
                "Check publication requirements without publishing a release.",
                "read",
                ("POST", "/application/data-products/{product_id}/validate"),
                ("POST", "/data-product-publications/validate"),
            ),
            permission(
                "data_product_publish",
                "Publish Product releases",
                "Publish validated releases; human ownership and current workflow rules still apply.",
                "publish",
                ("PUT", "/application/data-products/{product_id}"),
                ("POST", "/data-product-publications"),
                requires=(
                    "data_product_get",
                    "data_product_publish.nominate_owner",
                    "data_product_validate_publication",
                ),
            ),
        ],
    ),
    ApplicationApiPermissionGroup(
        code="glossaries",
        label="Glossaries and Terms",
        permissions=[
            permission(
                "glossary_read",
                "Read public Glossaries and published Terms",
                "Search public Glossaries and canonical published Business Terms in this exact Data Domain.",
                "read",
                ("GET", "/application/glossaries"),
                ("GET", "/application/glossaries/{glossary_id}"),
                ("GET", "/application/business-terms"),
                ("GET", "/application/business-terms/{term_id}"),
            ),
            permission(
                "glossary_relationship_read",
                "Read published Term relationships",
                "Read published Business Term assertions and public Glossary relationship vocabulary within this exact Data Domain.",
                "read",
                ("GET", "/application/business-terms/{term_id}/relationships"),
                ("GET", "/application/glossaries/{glossary_id}/relationship-types"),
                requires=("glossary_read",),
            ),
            permission(
                "glossary_write",
                "Create and edit public Glossaries",
                "Create a public Glossary with an explicit human owner and edit its name or description in this Data Domain.",
                "write",
                ("POST", "/application/glossaries"),
                ("PUT", "/application/glossaries/{glossary_id}"),
                requires=("glossary_read",),
            ),
            permission(
                "business_term_create_draft",
                "Create draft Business Terms",
                "Create a first draft in a readable public Glossary with a human owner. No Term editing or publication authority.",
                "write",
                ("POST", "/application/business-terms"),
                requires=("glossary_read",),
            ),
            permission(
                "glossary_publish",
                "Publish Business Term content",
                "Publish an exact current native Term draft in a public Glossary in this Data Domain. The explicit grant authorizes publication without a separate human approval. Pending relationship or Product-link proposals require the human workflow.",
                "publish",
                ("POST", "/application/business-terms/{term_id}/working/publish"),
                requires=("glossary_read", "business_term_read_draft"),
            ),
            permission(
                "business_term_read_draft",
                "Read Business Term drafts",
                "Read the current native draft or published baseline for authoring in public Glossaries in this Data Domain. Published searches remain unchanged.",
                "read",
                ("GET", "/application/business-terms/{term_id}/working"),
                requires=("glossary_read",),
            ),
            permission(
                "business_term_write",
                "Edit Business Term drafts",
                "Save name, definition and descriptive properties as an immutable working revision. Preserve ownership, kind and hierarchy; publication is separately granted.",
                "write",
                ("PUT", "/application/business-terms/{term_id}/working"),
                requires=("glossary_read", "business_term_read_draft"),
            ),
        ],
    ),
    ApplicationApiPermissionGroup(
        code="responsibilities",
        label="Domain responsibilities",
        permissions=[
            permission(
                "domain_responsibility_read",
                "Read domain responsibilities",
                "List the assigned Data Domain's owners and stewards by User ID and name. This does not grant ownership assignment or roster management.",
                "read",
                ("GET", "/application/domain/responsibilities"),
            ),
        ],
    ),
    ApplicationApiPermissionGroup(
        code="lineage",
        label="Lineage",
        permissions=[
            permission(
                "lineage_read",
                "Read persisted Asset lineage",
                "Read bounded stored data flow in this exact Data Domain and this application's own lineage receipts with validated unassigned-owner fallback. No provider calls or scan execution.",
                "read",
                ("GET", "/application/assets/{asset_id}/lineage"),
                ("GET", "/application/lineage/edges/{edge_id}"),
                requires=("asset_read",),
            ),
            permission(
                "lineage_write",
                "Maintain application lineage",
                "Connect and maintain this application's own Data Flow edges. Each endpoint must belong to this exact Data Domain, or be unassigned with an effective Data Owner on its responsibility roster. Explicit foreign assignments cannot be overridden.",
                "write",
                ("PUT", "/application/lineage/edges"),
                ("DELETE", "/application/lineage/edges/{edge_id}"),
                requires=("lineage_read",),
            ),
        ],
    ),
    ApplicationApiPermissionGroup(
        code="quality",
        label="Data Quality",
        permissions=[
            permission(
                "data_quality_mapping_read",
                "Read quality mappings",
                "Read catalog-to-quality mappings within this Data Domain.",
                "read",
                ("GET", "/application/data-quality/mappings"),
            ),
            permission(
                "data_quality_check_read",
                "Read quality Checks",
                "Read domain-owned Checks.",
                "read",
                ("GET", "/application/data-quality/checks"),
                ("GET", "/application/data-quality/checks/{check_id}"),
            ),
            permission(
                "data_quality_result_read",
                "Read quality Results",
                "Read quality evidence for domain-owned Checks.",
                "read",
                ("GET", "/application/data-quality/checks/{check_id}/results"),
            ),
            permission(
                "data_quality_check_create",
                "Create quality Checks",
                "Create application-owned Checks; other providers' Checks remain protected.",
                "write",
                ("POST", "/application/data-quality/checks"),
            ),
            permission(
                "data_quality_result_publish",
                "Publish quality Results",
                "Publish Results only for this application's own Checks.",
                "publish",
                ("POST", "/application/data-quality/checks/{check_id}/results"),
            ),
            permission(
                "data_quality_scan_submit",
                "Submit quality scans",
                "Collect Soda evidence for one authorized catalog without scanning physical metadata.",
                "write",
                ("POST", "/application/data-quality/scan-jobs"),
            ),
            permission(
                "data_quality_scan_job_read",
                "Read quality scan jobs",
                "Read this application's own quality scan jobs.",
                "read",
                ("GET", "/application/data-quality/scan-jobs/{run_id}"),
            ),
        ],
    ),
    ApplicationApiPermissionGroup(
        code="issues",
        label="Issues",
        permissions=[
            permission(
                "issue_read",
                "Read Issues",
                "Read Issues and retained evidence with public linked context in this exact Data Domain.",
                "read",
                ("GET", "/application/issues"),
                ("GET", "/application/issues/{issue_id}"),
                ("GET", "/application/issues/{issue_id}/evidence"),
                (
                    "GET",
                    "/application/issues/{issue_id}/evidence/{evidence_id}/attachment",
                ),
            ),
            permission(
                "issue_create",
                "Create Issues",
                "Report a concern in the application's accountable Data Domain; ownership remains a human decision.",
                "write",
                ("POST", "/application/issues"),
                requires=("issue_read",),
            ),
            permission(
                "issue_evidence_write",
                "Add Issue evidence",
                "Add narrative, URL, published Term revision or scoped quality-result evidence without approving verification.",
                "write",
                ("POST", "/application/issues/{issue_id}/evidence"),
                requires=("issue_read",),
            ),
            permission(
                "issue_workflow_write",
                "Update Issue progress",
                "Edit narratives, priority and timing; start triage or planned work, block/unblock and submit for human verification. No ownership, approval, closure or risk decisions.",
                "write",
                ("PATCH", "/application/issues/{issue_id}"),
                ("PATCH", "/application/issues/{issue_id}/planning"),
                ("POST", "/application/issues/{issue_id}/start-triage"),
                ("POST", "/application/issues/{issue_id}/start"),
                ("POST", "/application/issues/{issue_id}/block"),
                ("POST", "/application/issues/{issue_id}/unblock"),
                ("POST", "/application/issues/{issue_id}/submit-for-verification"),
                requires=("issue_read",),
            ),
        ],
    ),
    ApplicationApiPermissionGroup(
        code="scanning",
        label="Catalog scanning",
        permissions=[
            permission(
                "catalog_scan_scope_read",
                "Read scan scope",
                "Read catalog scope authorized for this exact Data Domain.",
                "read",
                ("GET", "/application/scan-scope"),
            ),
            permission(
                "catalog_scan_submit",
                "Submit catalog scans",
                "Queue one authorized catalog scan without changing source configuration.",
                "write",
                ("POST", "/application/catalog-scan-jobs"),
            ),
            permission(
                "catalog_scan_job_read",
                "Read catalog scan jobs",
                "Read only this application's own scan jobs.",
                "read",
                ("GET", "/application/catalog-scan-jobs/{job_id}"),
            ),
        ],
    ),
]

# Only implemented capabilities can enter an application's grant list.
AVAILABLE_PERMISSIONS = {
    item.code: item
    for group in PERMISSION_GROUPS
    for item in group.permissions
    if item.available
}


def validate_permissions(values: list[str]) -> list[str]:
    # Reject unknown, future and incomplete grants before any registration write.
    selected = set(values)
    if selected - AVAILABLE_PERMISSIONS.keys():
        raise ValueError("Select only available application API permissions")
    for code in selected:
        missing = set(AVAILABLE_PERMISSIONS[code].requires) - selected
        if missing:
            raise ValueError(
                f"{AVAILABLE_PERMISSIONS[code].label} requires: {', '.join(AVAILABLE_PERMISSIONS[value].label for value in sorted(missing))}"
            )
    return sorted(selected)
