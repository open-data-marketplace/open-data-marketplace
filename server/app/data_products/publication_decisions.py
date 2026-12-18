"""Evaluate publication rules on loaded values after the planner checks access.

The publication service owns authorization, row locks and release persistence.
"""

from pydantic import JsonValue

from app.data_products import ownership_transfer
from app.data_products.declaration_errors import DeclarationIssue, declaration_error
from app.data_products.model import DataProduct, DataProductRelease
from app.data_products.publication_declaration import invalid
from app.data_products.publication_schemas import (
    ComparedRelease,
    CompatibilityReport,
    semantic_version,
)
from app.data_products.release_compatibility import compare_release


def release_reference(release: DataProductRelease) -> ComparedRelease:
    # Identify the immutable baseline used for compatibility evidence.
    return ComparedRelease(
        id=release.id, data_product_id=release.data_product_id, version=release.version
    )


def reject_comparison(report: CompatibilityReport, *, status: int = 422) -> None:
    # Lead with the first blocker, retaining every issue for the caller.
    if report.blockers:
        report.permitted = False
        issue = report.blockers[0]
        error = declaration_error(
            issue.message, issue.code, issue.path, status=status, issues=report.blockers
        )
        if isinstance(error.detail, dict):
            error.detail["comparison"] = report.model_dump(mode="json")
        raise error


def replay_comparison(
    existing: DataProductRelease,
    document: dict[str, JsonValue],
    *,
    version: str,
    declaration_hash: str,
) -> CompatibilityReport:
    # A published version cannot be reused for a different declaration.
    if existing.declaration_sha256 != declaration_hash:
        report = compare_release(
            existing.schema_snapshot,
            existing.schema_snapshot,
            requested=version,
            compared=release_reference(existing),
            old_document=existing.declaration,
            new_document=document,
        )
        report.blockers = [
            DeclarationIssue(
                code="VERSION_CONTENT_CONFLICT",
                path="/version",
                message="This immutable version already exists with different content",
            )
        ]
        reject_comparison(report, status=409)
    # Older receipts without a comparison use only their own frozen evidence.
    return (
        CompatibilityReport.model_validate(existing.validation_report["comparison"])
        if "comparison" in existing.validation_report
        else compare_release(
            None,
            existing.schema_snapshot,
            requested=version,
            compared=None,
        )
    )


def require_release_owner(
    target: DataProduct | None,
    predecessor: DataProduct | None,
    owner_id: int,
    *,
    publish: bool,
    application: bool,
) -> None:
    # An application must stage a successor for human acknowledgement before publishing.
    if publish and target is None and predecessor is not None and application:
        raise invalid(
            "Each new major requires its own human ownership acknowledgement in My tasks. Stage it through PUT /application/data-products/{predecessor_id} first.",
            "OWNER_ACKNOWLEDGEMENT",
            "/version",
            status=409,
        )
    source = target or predecessor
    if source is not None and source.data_product_owner_id != owner_id:
        # A nominee may preview a transfer, but publication requires acceptance.
        if target is None or target.pending_data_product_owner_id != owner_id:
            raise invalid(
                "An administrator must nominate the new owner through ownership-proposals before publication",
                "OWNER_ACKNOWLEDGEMENT",
                "/team/members",
                status=409,
            )
        if publish and not ownership_transfer.accepted_owner(target, owner_id):
            raise invalid(
                "The nominated owner must acknowledge the transfer through My tasks",
                "OWNER_ACKNOWLEDGEMENT",
                "/team/members",
                status=409,
            )


def require_family_version(version: str, products: list[DataProduct]) -> None:
    # Once a newer major is published, older majors cannot introduce a lower new release.
    published = [
        product.current_published_version
        for product in products
        if product.current_published_version is not None
    ]
    if published:
        latest = max(published, key=semantic_version)
        if semantic_version(version) <= semantic_version(latest):
            raise invalid(
                f"Version {version} must be higher than the latest published family version {latest}. Choose a newer version; published versions cannot be overwritten.",
                "VERSION_PROGRESSION",
                "/version",
                status=409,
            )


def require_entry_version(
    version: tuple[int, int, int],
    *,
    target: DataProduct | None,
    predecessor: DataProduct | None,
    family_id: int | None,
) -> None:
    # Each catalogue entry represents one major within its Data Product Family.
    major, minor, patch = version
    if target is None:
        if minor or patch:
            raise invalid(
                "A new major starts at major.0.0", "VERSION_PROGRESSION", "/version"
            )
        if predecessor:
            if (
                family_id is None
                or predecessor.family_id != family_id
                or major != predecessor.major_version + 1
                or predecessor.current_published_version is None
            ):
                raise invalid(
                    "New major requires a published immediate predecessor in the same explicit family",
                    "TARGET_IDENTITY",
                    "/id",
                )
        elif major != 1:
            raise invalid(
                "An independent family starts at 1.0.0",
                "VERSION_PROGRESSION",
                "/version",
            )
    elif major != target.major_version:
        raise invalid(
            "A major release requires the explicit family/predecessor operation",
            "TARGET_IDENTITY",
            "/version",
        )


def adoption_predecessor(
    target: DataProduct,
    family_products: list[DataProduct],
    version: tuple[int, int, int],
) -> DataProduct | None:
    # Only the first release of a legacy entry can start without a predecessor.
    major, minor, patch = version
    if target.predecessor_id is not None:
        # A staged next-major entry must revalidate against its real immutable predecessor.
        staged_predecessor = next(
            (item for item in family_products if item.id == target.predecessor_id),
            None,
        )
        if (
            staged_predecessor is None
            or staged_predecessor.domain_id != target.domain_id
            or staged_predecessor.environment != target.environment
            or major != staged_predecessor.major_version + 1
            or minor
            or patch
        ):
            raise invalid(
                "Staged major has no valid immediate predecessor",
                "TARGET_IDENTITY",
                "/id",
            )
        return staged_predecessor
    if version != (1, 0, 0):
        raise invalid(
            "Legacy adoption establishes version 1.0.0",
            "VERSION_PROGRESSION",
            "/version",
        )
    return None
