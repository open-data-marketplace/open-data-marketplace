"""Translate steward publication selections into the shared release request."""

from collections.abc import Callable
from copy import deepcopy

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.data_products.declaration_errors import declaration_error
from app.data_products.membership import require_selectable_asset
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.data_products.publication_declaration import (
    extension,
    invalid,
    qualified_name_key,
    set_asset_change_motivation,
    text,
)
from app.data_products.publication_schemas import (
    PROFILE,
    PublishRequest,
    UiPublicationRequest,
    semantic_version,
)
from app.data_products.release_compatibility import snapshot_asset_ids
from app.domains.model import Domain
from app.users.model import User


def build_ui_publication(
    product: DataProduct,
    data: UiPublicationRequest,
    db: Session,
    *,
    read_predecessor: Callable[[int], DataProduct],
) -> PublishRequest:
    # Build the declaration in the caller's transaction so validation and publish see the same locks.
    try:
        major = semantic_version(data.version)[0]
    except ValueError as exc:
        raise invalid(str(exc), path="/version") from None
    requested = db.scalar(
        select(DataProductRelease)
        .join(DataProduct, DataProduct.id == DataProductRelease.data_product_id)
        .where(
            DataProduct.family_id == product.family_id,
            DataProduct.environment == product.environment,
            DataProduct.domain_id == product.domain_id,
            DataProduct.predecessor_id == product.id
            if data.new_major
            else DataProduct.id == product.id,
            DataProduct.major_version == major,
            DataProductRelease.version == data.version,
        )
    )
    if requested is not None:
        # Retry defaults bind to immutable evidence, not refreshed catalog state or a later release.
        if data.exposed_asset_ids is not None and set(
            data.exposed_asset_ids
        ) != snapshot_asset_ids(requested.schema_snapshot):
            raise declaration_error(
                "This version already exists with different output membership",
                "VERSION_CONTENT_CONFLICT",
                "/exposed_asset_ids",
                status=409,
            )
        document = deepcopy(requested.declaration)
        if data.name is not None:
            document["name"] = data.name
        if data.purpose is not None:
            description = document.get("description")
            if not isinstance(description, dict):
                raise invalid("Immutable declaration description is unavailable")
            description["purpose"] = data.purpose
        if data.motivation is not None:
            set_asset_change_motivation(document, data.motivation)
        return PublishRequest(
            declaration=document,
            confirmed=True,
            data_product_id=None if data.new_major else product.id,
            family_id=product.family_id if data.new_major else None,
            predecessor_id=product.id if data.new_major else None,
            expected_current_version=data.expected_current_version
            if not data.new_major
            else None,
            expected_revision=data.expected_revision,
        )
    selected_owner_id = data.data_product_owner_id or product.data_product_owner_id
    owner = db.get(User, selected_owner_id)
    domain = db.get(Domain, product.domain_id)
    if owner is None or domain is None:
        raise invalid("Product ownership or domain reference is unavailable")
    ids = (
        data.exposed_asset_ids
        if data.exposed_asset_ids is not None
        else list(
            db.scalars(
                select(DataProductAsset.asset_id)
                .where(DataProductAsset.data_product_id == product.id)
                .order_by(DataProductAsset.asset_id)
                .with_for_update()
            )
        )
    )
    if not ids or len(set(ids)) != len(ids):
        raise invalid("Select unique explicit output Assets", path="/exposed_asset_ids")
    assets = list(db.scalars(select(Asset).where(Asset.id.in_(ids)).order_by(Asset.id)))
    if len(assets) != len(ids):
        raise invalid(
            "Every selected output must resolve to an existing Asset",
            path="/exposed_asset_ids",
        )
    previous = (
        db.scalar(
            select(DataProductRelease).where(
                DataProductRelease.data_product_id == product.id,
                DataProductRelease.version == product.current_published_version,
            )
        )
        if product.current_published_version
        else None
    )
    if previous is None and product.predecessor_id is not None:
        # An unpublished staged major retains its predecessor's passive declaration and logical aliases.
        predecessor = read_predecessor(product.predecessor_id)
        if predecessor.current_published_version:
            previous = db.scalar(
                select(DataProductRelease).where(
                    DataProductRelease.data_product_id == predecessor.id,
                    DataProductRelease.version == predecessor.current_published_version,
                )
            )
    document: dict[str, JsonValue] = (
        deepcopy(previous.declaration)
        if previous
        else {
            "apiVersion": "v1.1.0",
            "kind": "DataProduct",
            "outputPorts": [],
            "customProperties": [
                {
                    "property": "marketplace",
                    "vendor": "marketplace",
                    "value": {"profile": PROFILE},
                }
            ],
        }
    )
    document.update(
        {
            "id": product.family_public_id,
            "version": data.version,
            "name": data.name or product.name,
            "domain": domain.name,
            "type": product.type,
            "status": "active",
        }
    )
    description = document.get("description")
    if not isinstance(description, dict):
        description = {}
        document["description"] = description
    description["purpose"] = data.purpose or product.definition
    # The release's existing immutable declaration stores the reason, not the Product description.
    set_asset_change_motivation(document, data.motivation)
    team = document.get("team")
    if not isinstance(team, dict):
        team = {}
        document["team"] = team
    members = team.get("members")
    members = members if isinstance(members, list) else []
    old_owner = next(
        (
            member
            for member in members
            if isinstance(member, dict) and member.get("role") == "owner"
        ),
        {},
    )
    previous_owner = previous.resolved_references.get("owner") if previous else None
    owner_member: dict[str, JsonValue] = (
        deepcopy(old_owner)
        if isinstance(previous_owner, dict) and previous_owner.get("id") == owner.id
        else {}
    )
    owner_member.update({"username": owner.username, "role": "owner"})
    if "email" in owner_member:
        owner_member["email"] = owner.email
    # Preserve the published team ordering and passive responsibilities while refreshing its Owner reference.
    team["members"] = (
        [
            owner_member
            if isinstance(member, dict) and member.get("role") == "owner"
            else member
            for member in members
        ]
        if old_owner
        else [*members, owner_member]
    )
    root = extension(document.get("customProperties"))
    root.pop("owner_email_reference_kind", None)
    root.update(
        {
            "domain_id": product.domain_id,
            "environment": product.environment,
            "owner_reference_kind": "username",
            "update_frequency": product.update_frequency,
        }
    )
    if product.data_format == "unstructured":
        root["data_format"] = product.data_format
    if data.new_major:
        root["predecessor_id"] = product.id
    elif product.predecessor_id:
        root["predecessor_id"] = product.predecessor_id
    else:
        root.pop("predecessor_id", None)
    old_elements = previous.schema_snapshot.get("elements") if previous else {}
    old_locations: dict[int, tuple[str, dict[str, JsonValue]]] = {}
    ports: dict[str, dict[str, JsonValue]] = {}
    raw_ports = document.get("outputPorts")
    if isinstance(raw_ports, list):
        for port in raw_ports:
            if not isinstance(port, dict):
                continue
            port_name = text(port, "name")
            profile = extension(port.get("customProperties"))
            elements = profile.get("elements")
            if isinstance(elements, list) and isinstance(old_elements, dict):
                for element in elements:
                    if isinstance(element, dict):
                        historical = old_elements.get(
                            f"{port_name}/{element.get('logical_name')}"
                        )
                        qualified_name = element.get("qualified_name")
                        if historical is None and isinstance(qualified_name, str):
                            # UI edits of API-created Products retain the same stable physical identity.
                            stable_name = qualified_name_key(qualified_name)
                            historical = old_elements.get(f"{port_name}/{stable_name}")
                            if historical is not None:
                                element = {**element, "logical_name": stable_name}
                        asset_id = (
                            historical.get("asset_id")
                            if isinstance(historical, dict)
                            else None
                        )
                        if isinstance(asset_id, int):
                            old_locations[asset_id] = (port_name, deepcopy(element))
            profile["elements"] = []
            ports[port_name] = port
    locations: dict[int, tuple[str, str]] = {}
    mappings: dict[int, tuple[str, dict[str, JsonValue]]] = {}
    reserved_names = {
        text(element, "logical_name") for _port, element in old_locations.values()
    }
    existing_memberships = set(
        db.scalars(
            select(DataProductAsset.asset_id).where(
                DataProductAsset.data_product_id == product.id
            )
        )
    )
    for asset in assets:
        if (
            asset.asset_type.code
            not in (
                "database",
                "schema",
                "table",
                "view",
                "column",
                "collection",
                "field",
                "volume",
                "directory",
            )
            or not asset.external_qualified_name
        ):
            raise invalid(
                "UI publication requires supported schema Assets with exact Qualified Names",
                path="/exposed_asset_ids",
            )
        old = old_locations.get(asset.id)
        if data.new_major or asset.id not in existing_memberships:
            # A successor creates new links. Existing entries can keep their historical outputs.
            if product.data_format != "unstructured":
                require_selectable_asset(asset)
        name = asset.name.replace("/", "_")
        if not old:
            # Catalog names may repeat across schemas; preserve every existing published logical path.
            suffix = 0
            while name in reserved_names:
                marker = f"_{asset.id}" + (f"_{suffix}" if suffix else "")
                name = asset.name.replace("/", "_")[: 255 - len(marker)] + marker
                suffix += 1
            reserved_names.add(name)
        default_element: dict[str, JsonValue] = {
            "logical_name": name,
            "kind": asset.asset_type.code,
        }
        port_name, element = old if old else ("catalog", default_element)
        element["qualified_name"] = asset.external_qualified_name
        if product.data_format == "unstructured":
            element.update(
                format="okf",
                entry_point="index.md",
                validation_evidence="okf-validation.json",
            )
        mappings[asset.id] = (port_name, element)
        locations[asset.id] = (port_name, text(element, "logical_name"))
    for asset in assets:
        port_name, element = mappings[asset.id]
        if asset.asset_type.code in {"column", "field"}:
            parents = list(
                db.scalars(
                    select(AssetRelationship.source_asset_id)
                    .join(AssetRelationshipType)
                    .where(
                        AssetRelationshipType.code == "contains",
                        AssetRelationship.target_asset_id == asset.id,
                        AssetRelationship.source_asset_id.in_(
                            [
                                item.id
                                for item in assets
                                if item.asset_type.code
                                in ("table", "view", "collection")
                            ]
                        ),
                    )
                )
            )
            if len(parents) != 1:
                raise invalid(
                    "Select exactly one explicit table/view parent for each column",
                    path="/exposed_asset_ids",
                )
            port_name, parent_name = locations[parents[0]]
            element["parent"] = parent_name
        if port_name not in ports:
            ports[port_name] = {
                "name": port_name,
                "customProperties": [
                    {
                        "property": "marketplace",
                        "vendor": "marketplace",
                        "value": {"profile": PROFILE, "elements": []},
                    }
                ],
            }
        elements = extension(ports[port_name].get("customProperties"))["elements"]
        if not isinstance(elements, list):
            raise invalid("Generated UI interface is unavailable")
        element.pop("description", None)
        elements.append(element)
    document["outputPorts"] = [
        port
        for port in ports.values()
        if extension(port.get("customProperties"))["elements"]
    ]
    return PublishRequest(
        declaration=document,
        confirmed=True,
        data_product_id=None if data.new_major else product.id,
        family_id=product.family_id if data.new_major else None,
        predecessor_id=product.id if data.new_major else None,
        expected_current_version=None
        if data.new_major
        else data.expected_current_version,
        expected_revision=data.expected_revision,
    )
