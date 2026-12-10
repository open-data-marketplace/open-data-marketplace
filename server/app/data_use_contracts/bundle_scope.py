"""Resolve bundle boundaries from immutable releases and validate complete decisions."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.data_products.model import DataProduct, DataProductRelease
from app.data_products.okf_assets import bundle_location, eligible
from app.data_products.publication_declaration import extension
from app.data_use_contracts.policy_validation_errors import invalid
from app.data_use_contracts.requested_scope import effective_codes
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    BundleBinding,
    BundleLocation,
)


def release_inventory(release: DataProductRelease) -> list[BundleBinding]:
    # Published membership IDs come from the release evidence, never today's product membership.
    snapshot = release.schema_snapshot.get("elements", {})
    assert isinstance(snapshot, dict)
    identity_by_name = {
        row.get("qualified_name"): row
        for row in snapshot.values()
        if isinstance(row, dict) and isinstance(row.get("qualified_name"), str)
    }
    ports = release.declaration.get("outputPorts", [])
    assert isinstance(ports, list)
    result = []
    for port in ports:
        if not isinstance(port, dict):
            continue
        elements = extension(port.get("customProperties")).get("elements", [])
        assert isinstance(elements, list)
        for mapping in elements:
            if not isinstance(mapping, dict) or mapping.get("kind") not in (
                "volume",
                "directory",
            ):
                continue
            qualified_name = mapping.get("qualified_name")
            identity = (
                identity_by_name.get(qualified_name)
                if isinstance(qualified_name, str)
                else None
            )
            if identity is None or not bundle_location(
                qualified_name if isinstance(qualified_name, str) else None
            ):
                raise invalid(
                    "BUNDLE_RELEASE",
                    "data_product_ids",
                    "Published bundle evidence is incomplete",
                )
            result.append(
                BundleBinding.model_validate(
                    {
                        "data_product_id": release.data_product_id,
                        "bundle_asset_id": identity["asset_id"],
                        "release_id": release.id,
                        "release_version": release.version,
                        "kind": mapping["kind"],
                        "logical_name": mapping.get("logical_name")
                        or identity.get("catalog_name"),
                        "qualified_name": qualified_name,
                        "description": identity.get("description"),
                    }
                )
            )
    if not result or len({b.bundle_asset_id for b in result}) != len(result):
        raise invalid(
            "BUNDLE_RELEASE",
            "data_product_ids",
            "Select a published release with a unique bundle inventory",
        )
    return sorted(result, key=lambda b: b.bundle_asset_id)


def product_formats(db: Session, product_ids: set[int]) -> set[int]:
    # Structured products retain their existing request path, including legacy products.
    return set(
        db.scalars(
            select(DataProduct.id).where(
                DataProduct.id.in_(product_ids),
                DataProduct.data_format == "unstructured",
            )
        )
    )


def requested_bundles(db: Session, product_ids: set[int]) -> list[BundleBinding]:
    # Initial consumer scope is limited to the currently published, eligible release of each selected product.
    if not product_ids:
        return []
    releases = list(
        db.scalars(
            select(DataProductRelease)
            .join(
                DataProduct,
                DataProduct.id == DataProductRelease.data_product_id,
            )
            .where(
                DataProduct.id.in_(product_ids),
                DataProduct.status == "published",
                DataProductRelease.version == DataProduct.current_published_version,
            )
            .order_by(DataProductRelease.data_product_id)
        )
    )
    if {r.data_product_id for r in releases} != product_ids:
        raise invalid(
            "BUNDLE_RELEASE",
            "data_product_ids",
            "Select an eligible Published unstructured product",
        )
    bindings = [
        binding for release in releases for binding in release_inventory(release)
    ]
    if len(bindings) > 500:
        raise invalid(
            "REQUESTABLE_SCOPE",
            "data_product_ids",
            "A request supports at most 500 OKF bundles",
        )
    current = {
        asset.id: asset
        for asset in db.scalars(
            select(Asset).where(
                Asset.id.in_({binding.bundle_asset_id for binding in bindings}),
                eligible(),
            )
        )
    }
    if any(
        current.get(binding.bundle_asset_id) is None
        or current[binding.bundle_asset_id].external_qualified_name
        != binding.qualified_name
        for binding in bindings
    ):
        raise invalid(
            "BUNDLE_UNAVAILABLE",
            "data_product_ids",
            "A published knowledge bundle is unavailable or has moved. Review the current publication.",
        )
    roots = {"/".join(binding.qualified_name.split("/")[:6]) for binding in bindings}
    volumes = dict(
        db.execute(
            select(Asset.external_qualified_name, Asset.id)
            .join(AssetType)
            .where(Asset.external_qualified_name.in_(roots), AssetType.code == "volume")
        ).all()
    )
    codes = effective_codes(db, set(current))
    enriched = []
    for binding in bindings:
        asset = current[binding.bundle_asset_id]
        source = asset.source_system
        path = bundle_location(binding.qualified_name)
        parts = binding.qualified_name.split("/")
        volume_id = volumes.get("/".join(parts[:6]))
        if source is None or path is None or volume_id is None:
            raise invalid(
                "BUNDLE_LOCATION",
                "data_product_ids",
                "Published bundle lacks its catalogue or volume identity",
            )
        catalog, schema, volume, *directory = path
        location = BundleLocation(
            source_system_id=source.id,
            source_system_code=source.code,
            source_type="databricks_unity_catalog",
            environment=source.environment,
            catalog=catalog,
            schema_name=schema,
            volume=volume,
            volume_asset_id=volume_id,
            directory_parts=directory,
            server_reference="/".join(parts[:5]),
            canonical_uri=binding.qualified_name,
        )
        enriched.append(
            binding.model_copy(
                update={
                    "classification_code": codes[binding.bundle_asset_id],
                    "odcs_object_id": f"product-{binding.data_product_id}-{binding.kind}-{binding.bundle_asset_id}",
                    "location": location,
                    "entry_point": "index.md",
                    "validation_evidence": "okf-validation.json",
                    "inclusion_scope": "recursive",
                }
            )
        )
    return enriched


def validate_bundle_decisions(
    bindings: list[BundleBinding],
    policies: AccessPolicyDocument,
    *,
    check_overlap: bool = True,
) -> None:
    # Every published root must have one explicit decision on submitted and approved revisions.
    expected = {(b.data_product_id, b.bundle_asset_id): b for b in bindings}
    actions = {
        (b.data_product_id, b.bundle_asset_id): b.action for b in policies.bundles
    }
    if expected.keys() != actions.keys() or len(expected) != len(bindings):
        raise invalid(
            "BUNDLE_SCOPE",
            "policies.bundles",
            "Review every published knowledge bundle exactly once",
        )
    excluded = [
        expected[key].qualified_name
        for key, action in actions.items()
        if action == "exclude"
    ]
    included = [
        expected[key].qualified_name
        for key, action in actions.items()
        if action == "include"
    ]
    if check_overlap and any(
        path == root or path.startswith(root + "/") or root.startswith(path + "/")
        for root in included
        for path in excluded
    ):
        raise invalid(
            "BUNDLE_OVERLAP",
            "policies.bundles",
            "Included and excluded bundles cannot overlap. Use the same decision for overlapping roots.",
        )


def validate_release_bindings(
    db: Session, bindings: list[BundleBinding], product_ids: set[int]
) -> None:
    # Later reviews must use the captured release, even after the catalogue publishes a successor.
    if {b.data_product_id for b in bindings} != product_ids:
        raise invalid(
            "BUNDLE_RELEASE",
            "customProperties",
            "Unstructured products require their captured bundle inventory",
        )
    for product_id in sorted(product_ids):
        selected = [b for b in bindings if b.data_product_id == product_id]
        release = db.get(DataProductRelease, selected[0].release_id)
        if release is None or release.data_product_id != product_id:
            raise invalid(
                "BUNDLE_RELEASE",
                "customProperties",
                "Bundle release must belong to the requested product",
            )
        if [
            b.model_dump(
                exclude={
                    "classification_code",
                    "odcs_object_id",
                    "location",
                    "entry_point",
                    "validation_evidence",
                    "inclusion_scope",
                }
            )
            for b in sorted(selected, key=lambda b: b.bundle_asset_id)
        ] != [
            b.model_dump(
                exclude={
                    "classification_code",
                    "odcs_object_id",
                    "location",
                    "entry_point",
                    "validation_evidence",
                    "inclusion_scope",
                }
            )
            for b in release_inventory(release)
        ]:
            raise invalid(
                "BUNDLE_RELEASE",
                "customProperties",
                "Bundle identities must match the captured publication",
            )
