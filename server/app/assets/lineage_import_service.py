"""Plan and atomically create custom lineage in the existing Asset relationship graph."""

import hashlib
import json
from graphlib import CycleError, TopologicalSorter
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.assets.canonical_uri import AssetUri, parse_asset_uri
from app.assets.lineage_access import writable_source_ids
from app.assets.lineage_import_schemas import (
    ImportRelation,
    LineageDocument,
    LineageImportRequest,
    LineageIssue,
    LineageResolution,
    LineageValidation,
    ManualLineageRequest,
)
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.assets.relationship_service import validate_relationship
from app.assets.schemas import AssetCreate
from app.assets.service import stage_lineage_asset
from app.audit.service import set_audit_actor
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
)
from app.core.config import lineage_import_max_bytes, lineage_import_settings
from app.source_systems.model import SourceSystem
from app.users.model import User


def validate_import(
    data: LineageImportRequest,
    db: Session,
    user: User,
    *,
    manual_ids: dict[str, int] | None = None,
    lock: bool = False,
) -> LineageValidation:
    # Syntax and shape errors return safe field locations, never uploaded field values.
    report = LineageValidation()

    def issue(code: str, path: str, message: str, severity: str = "error") -> None:
        report.issues.append(
            LineageIssue(
                severity="warning" if severity == "warning" else "error",
                code=code,
                path=path,
                message=message,
            )
        )

    try:
        content_size = len(data.content.encode("utf-8"))
    except UnicodeError:
        issue(
            "INVALID_JSON", "content", "Choose a JSON document with valid UTF-8 text."
        )
        return finish(report)
    if content_size > lineage_import_max_bytes():
        issue(
            "FILE_TOO_LARGE",
            "content",
            "The JSON file exceeds the configured upload limit.",
        )
        return finish(report)
    try:
        raw = json.loads(data.content)
    except (ValueError, RecursionError):
        issue("INVALID_JSON", "content", "Choose a well-formed JSON document.")
        return finish(report)
    if isinstance(raw, dict) and raw.get("version") != "1.0":
        issue("UNSUPPORTED_VERSION", "version", "The required schema version is 1.0.")
        return finish(report)
    try:
        document = LineageDocument.model_validate(raw)
    except ValidationError as error:
        for item in error.errors(
            include_input=False, include_context=False, include_url=False
        ):
            path = ".".join(str(part) for part in item["loc"]) or "document"
            issue(
                "INVALID_STRUCTURE",
                path,
                "This field is missing, unsupported or has an invalid value.",
            )
        return finish(report)
    settings = lineage_import_settings()
    if (
        len(document.assets) > settings.max_assets
        or len(document.relations) > settings.max_relations
        or sum(len(relation.columnMappings) for relation in document.relations)
        > settings.max_column_mappings
    ):
        issue(
            "GRAPH_LIMIT_EXCEEDED",
            "document",
            "The graph exceeds configured asset, relationship or column mapping limits.",
        )
        return finish(report)
    report.summary.assets = len(document.assets)
    report.summary.relations = len(document.relations)
    if not document.assets or not document.relations:
        issue(
            "EMPTY_GRAPH",
            "relations",
            "Include at least two assets and a relationship.",
        )

    # Resolve by registered source code and exact qualified identity, never by display name.
    parsed = {}
    for index, declaration in enumerate(document.assets):
        try:
            parsed[index] = (
                AssetUri(declaration.uri, "", "", "")
                if manual_ids is not None and declaration.uri in manual_ids
                else parse_asset_uri(declaration.uri)
            )
        except ValueError as error:
            issue("INVALID_URI", f"assets[{index}].uri", str(error))
    sources = {
        source.code: source
        for source in db.scalars(
            select(SourceSystem).where(
                SourceSystem.code.in_({uri.source_key for uri in parsed.values()})
            )
        )
    }
    candidate_statement = (
        select(Asset)
        .options(joinedload(Asset.asset_type))
        .where(
            Asset.source_system_id.in_({source.id for source in sources.values()}),
            Asset.external_qualified_name.in_(
                {uri.canonical for uri in parsed.values()}
            ),
        )
    )
    if lock:
        candidate_statement = candidate_statement.with_for_update(of=Asset)
    candidates = db.scalars(candidate_statement).all()
    overrides = {
        asset.id: asset
        for asset in db.scalars(
            select(Asset)
            .options(joinedload(Asset.asset_type))
            .where(
                Asset.id.in_(
                    set(data.mappings.values()) | set((manual_ids or {}).values())
                )
            )
        )
    }
    allowed = writable_source_ids(db, user)
    # Planning creates transient placeholders only; validation never adds assets to the session.
    table_type = db.scalar(
        select(AssetType).where(
            AssetType.code == "table", AssetType.is_active.is_(True)
        )
    )
    requested_creation = set(data.create_assets)
    declared_uris = {asset.uri for asset in document.assets}
    if requested_creation - declared_uris:
        issue(
            "CREATION_UNDECLARED",
            "create_assets",
            "Create only assets declared in this document.",
        )
    if requested_creation & data.mappings.keys():
        issue(
            "RESOLUTION_CONFLICT",
            "create_assets",
            "Choose either an existing asset or creation for each path.",
        )
    resolved: dict[str, Asset] = {}
    seen: set[str] = set()
    for index, declaration in enumerate(document.assets):
        path = f"assets[{index}].uri"
        uri = parsed.get(index)
        if uri is None:
            # Invalid identifiers may contain credentials; only return a safe label.
            report.resolutions.append(
                LineageResolution(
                    uri="Invalid identifier",
                    type=declaration.type,
                    status="Invalid URI",
                )
            )
            continue
        row = LineageResolution(
            uri=uri.canonical, type=declaration.type, status="Not found"
        )
        report.resolutions.append(row)
        if uri.canonical in seen:
            row.status = "Duplicate reference"
            issue(
                "DUPLICATE_ASSET", path, "Declare each canonical asset URI only once."
            )
            continue
        seen.add(uri.canonical)
        if manual_ids is not None:
            asset = overrides.get(manual_ids.get(declaration.uri, -1))
            matches = (
                [asset] if asset and asset.asset_type.code == declaration.type else []
            )
        else:
            source = sources.get(uri.source_key)
            if source is None:
                issue(
                    "SOURCE_NOT_FOUND",
                    path,
                    "The source system code is not registered.",
                )
                continue
            if allowed is not None and source.id not in allowed:
                row.status = "Unauthorized"
                issue(
                    "ASSET_UNAUTHORIZED",
                    path,
                    "This source system is outside your application domain permissions.",
                )
                continue
            if source.source_type != "mysql":
                issue(
                    "SOURCE_TECHNOLOGY_MISMATCH",
                    path,
                    "The URI technology does not match the registered source system.",
                )
                continue
            matches = [
                asset
                for asset in candidates
                if asset.source_system_id == source.id
                and asset.external_qualified_name == uri.canonical
                and asset.asset_type.code == declaration.type
            ]
        if declaration.uri in data.mappings:
            override = overrides.get(data.mappings[declaration.uri])
            matches = (
                [override]
                if override and override.asset_type.code == declaration.type
                else []
            )
        if not matches:
            # A canonical MySQL path identifies a table, never a column or an invented asset type.
            source = sources.get(uri.source_key)
            has_identity = (
                any(
                    asset.source_system_id == source.id
                    and asset.external_qualified_name == uri.canonical
                    for asset in candidates
                )
                if source
                else False
            )
            row.can_create = bool(
                manual_ids is None
                and source
                and source.is_active
                and declaration.type == "table"
                and table_type
                and not has_identity
                and declaration.uri not in data.mappings
            )
            if row.can_create and source is not None:
                row.source_system_name = source.name
            if (
                declaration.uri in requested_creation
                and row.can_create
                and source is not None
                and table_type is not None
            ):
                try:
                    AssetCreate(
                        asset_type_id=table_type.id,
                        name=uri.table,
                        source_system_id=source.id,
                        external_qualified_name=uri.canonical,
                    )
                except ValidationError:
                    issue(
                        "ASSET_IDENTITY_INVALID",
                        path,
                        "The qualified name or table name exceeds the catalogue limits.",
                    )
                    row.can_create = False
                    continue
                row.status, row.name = "Create on import", uri.table
                resolved[declaration.uri] = Asset(
                    id=-(index + 1),
                    name=uri.table,
                    asset_type_id=table_type.id,
                    source_system_id=source.id,
                    external_qualified_name=uri.canonical,
                    status="active",
                    origin="manual",
                )
                continue
            issue(
                "ASSET_NOT_FOUND",
                path,
                "Asset could not be resolved. Map existing metadata or explicitly choose creation under its registered source system.",
            )
            continue
        if len(matches) > 1:
            row.status = "Ambiguous"
            issue(
                "ASSET_AMBIGUOUS",
                path,
                "More than one exact technical match exists. Select the intended asset.",
            )
            continue
        asset = matches[0]
        if allowed is not None and asset.source_system_id not in allowed:
            row.status = "Unauthorized"
            issue(
                "ASSET_UNAUTHORIZED",
                path,
                "You do not have permission to create lineage for this asset.",
            )
            continue
        if asset.status in {"archived", "missing"}:
            issue(
                "ASSET_UNAVAILABLE",
                path,
                "Archived or missing assets cannot be linked.",
            )
            continue
        row.status, row.asset_id, row.name = (
            "Matched",
            asset.id,
            asset.display_name or asset.name,
        )
        resolved[declaration.uri] = asset

    # Validate declared endpoints and domain pair rules before planning any writes.
    relationship_type = db.scalar(
        select(AssetRelationshipType)
        .options(selectinload(AssetRelationshipType.constraints))
        .where(
            AssetRelationshipType.code == "data_flow",
            AssetRelationshipType.is_active.is_(True),
        )
    )
    if relationship_type is None:
        issue(
            "TYPE_UNAVAILABLE",
            "relations",
            "The data flow relationship type is not configured.",
        )
        return finish(report)
    asset_ids = {asset.id for asset in resolved.values()}
    existing_statement = select(AssetRelationship).where(
        AssetRelationship.relationship_type_id == relationship_type.id,
        AssetRelationship.source_asset_id.in_(asset_ids),
        AssetRelationship.target_asset_id.in_(asset_ids),
    )
    # Publishing must see relationships committed while waiting for the source lock,
    # even when authentication began before another import committed.
    if lock:
        # Endpoints are already resolved through eligible Asset reads above. Avoid visibility
        # subqueries using an older snapshot after another importer commits a new endpoint.
        existing_statement = existing_statement.with_for_update().execution_options(
            include_excluded_assets=True
        )
    existing = {
        (edge.source_asset_id, edge.target_asset_id): edge
        for edge in db.scalars(existing_statement)
    }
    column_rows = db.execute(
        select(AssetRelationship.source_asset_id, Asset)
        .join(Asset, AssetRelationship.target_asset_id == Asset.id)
        .join(
            AssetRelationshipType,
            AssetRelationship.relationship_type_id == AssetRelationshipType.id,
        )
        .options(joinedload(Asset.asset_type))
        .where(
            AssetRelationshipType.code == "contains",
            AssetRelationship.source_asset_id.in_(asset_ids),
        )
    ).all()
    columns: dict[int, set[str]] = {}
    ambiguous_columns: set[tuple[int, str]] = set()
    for parent_id, child in column_rows:
        if child.asset_type.code == "column":
            names = columns.setdefault(parent_id, set())
            if child.name in names:
                ambiguous_columns.add((parent_id, child.name))
            names.add(child.name)
    declared = {asset.uri for asset in document.assets}
    identities: set[tuple[int, int]] = set()
    requested_metadata: dict[tuple[int, int], dict[str, object]] = {}
    graph: dict[int, set[int]] = {}
    for index, relation in enumerate(document.relations):
        path = f"relations[{index}]"
        if relation.source not in declared or relation.to not in declared:
            issue(
                "ENDPOINT_UNDECLARED",
                path,
                "Both endpoints must reference declared asset URIs.",
            )
            continue
        source_asset, target_asset = (
            resolved.get(relation.source),
            resolved.get(relation.to),
        )
        if source_asset is None or target_asset is None:
            continue
        try:
            validate_relationship(relationship_type, source_asset, target_asset)
        except HTTPException:
            issue(
                "RELATIONSHIP_NOT_ALLOWED",
                path,
                "This source and target combination is not permitted by the relationship type.",
            )
        identity = (source_asset.id, target_asset.id)
        if identity in identities:
            if requested_metadata[identity] != relation_metadata(relation):
                issue(
                    "METADATA_CONFLICT",
                    path,
                    "Repeated relationships have conflicting metadata. Keep one definition.",
                )
            report.summary.duplicates += 1
            issue(
                "DUPLICATE_RELATIONSHIP",
                path,
                "This relationship is repeated and will be reused.",
                "warning",
            )
        else:
            prior = existing.get(identity)
            if prior:
                report.summary.reused += 1
                requested = relation_metadata(relation)
                if any(
                    value != (prior.metadata_json or {}).get(key)
                    for key, value in requested.items()
                ):
                    issue(
                        "METADATA_CONFLICT",
                        path,
                        "An existing relationship has different transformation or column mappings; it will not be overwritten.",
                    )
            else:
                report.summary.created += 1
        requested_metadata[identity] = relation_metadata(relation)
        identities.add(identity)
        graph.setdefault(target_asset.id, set()).add(source_asset.id)
        for mapping in relation.columnMappings:
            for asset, name in (
                (source_asset, mapping.source),
                (target_asset, mapping.to),
            ):
                if asset.id not in columns:
                    issue(
                        "COLUMNS_UNAVAILABLE",
                        path + ".columnMappings",
                        "Column metadata is unavailable; remove the mappings or register columns before importing.",
                    )
                elif (asset.id, name) in ambiguous_columns:
                    issue(
                        "COLUMN_AMBIGUOUS",
                        path + ".columnMappings",
                        "A mapped column has multiple registered matches; correct its column metadata before importing.",
                    )
                elif name not in columns[asset.id]:
                    issue(
                        "COLUMN_NOT_FOUND",
                        path + ".columnMappings",
                        "A mapped column does not exist on its asset.",
                    )
    try:
        tuple(TopologicalSorter(graph).static_order())
    except CycleError:
        issue(
            "CYCLE_DETECTED",
            "relations",
            "This graph contains a cycle. Marketplace permits cyclic data flows; review the dependency carefully.",
            "warning",
        )
    if not any(
        item.code in {"INVALID_URI", "ENDPOINT_UNDECLARED"} for item in report.issues
    ):
        report.document = document
    return finish(report)


def relation_metadata(relation: ImportRelation) -> dict[str, object]:
    # Store only explicit transformation semantics; provenance is immutable on reuse.
    result = {}
    if relation.transformation is not None:
        result["transformation"] = relation.transformation.model_dump()
    if relation.columnMappings:
        result["columnMappings"] = [
            mapping.model_dump(by_alias=True) for mapping in relation.columnMappings
        ]
    return result


def finish(report: LineageValidation) -> LineageValidation:
    # Derive totals from the report so clients never need to infer blocking severity.
    report.summary.errors = sum(item.severity == "error" for item in report.issues)
    report.summary.warnings = sum(item.severity == "warning" for item in report.issues)
    report.summary.matched = sum(
        item.status == "Matched" for item in report.resolutions
    )
    report.summary.assets_created = sum(
        item.status == "Create on import" for item in report.resolutions
    )
    report.summary.unresolved = (
        report.summary.assets - report.summary.matched - report.summary.assets_created
    )
    report.valid = report.summary.errors == 0
    return report


def import_lineage(
    data: LineageImportRequest,
    db: Session,
    user: User,
    *,
    manual_ids: dict[str, int] | None = None,
) -> LineageValidation:
    # Lock source rows in stable order so concurrent imports share one identity decision.
    try:
        db.scalars(
            select(SourceSystem)
            .order_by(SourceSystem.id)
            .with_for_update(of=SourceSystem)
        ).all()
        report = validate_import(data, db, user, manual_ids=manual_ids, lock=True)
        if not report.valid or report.document is None:
            db.rollback()
            raise HTTPException(
                status_code=422, detail=report.model_dump(by_alias=True)
            )
        set_audit_actor(db, user)
        import_id = str(uuid4())
        relationship_type_id = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "data_flow"
            )
        )
        # Use the normal asset creation rules without committing before every relationship is ready.
        for row in report.resolutions:
            if row.status != "Create on import":
                continue
            uri = parse_asset_uri(row.uri)
            source_id = db.scalar(
                select(SourceSystem.id).where(SourceSystem.code == uri.source_key)
            )
            type_id = db.scalar(select(AssetType.id).where(AssetType.code == "table"))
            assert source_id is not None and type_id is not None
            asset = stage_lineage_asset(
                AssetCreate(
                    asset_type_id=type_id,
                    name=uri.table,
                    source_system_id=source_id,
                    external_qualified_name=uri.canonical,
                    metadata_json={
                        "origin": "lineage_import",
                        "import_id": import_id,
                        "created_by": user.id,
                    },
                ),
                db,
                user,
            )
            db.flush()
            row.asset_id = asset.id
        ids = {
            row.uri: row.asset_id
            for row in report.resolutions
            if row.asset_id is not None
        }
        assets = list(db.scalars(select(Asset).where(Asset.id.in_(ids.values()))))
        if assets:
            require_contribution(
                db,
                user,
                authorized=True,
                action=CA.IMPORT,
                scopes=[
                    ContributionScope(CS.ASSET_LINEAGE, asset.resolve_domain_id())
                    for asset in assets
                ],
            )
        # Original spellings may differ from their canonical percent encoding.
        resolved = {
            asset.uri: ids[
                asset.uri
                if manual_ids is not None
                else parse_asset_uri(asset.uri).canonical
            ]
            for asset in report.document.assets
        }
        # Current identity reads stay bounded to the endpoints validated for this import.
        existing = set(
            tuple(row)
            for row in db.execute(
                select(
                    AssetRelationship.source_asset_id, AssetRelationship.target_asset_id
                )
                .where(
                    AssetRelationship.relationship_type_id == relationship_type_id,
                    AssetRelationship.source_asset_id.in_(ids.values()),
                    AssetRelationship.target_asset_id.in_(ids.values()),
                )
                .with_for_update()
                .execution_options(include_excluded_assets=True)
            ).all()
        )
        for relation in report.document.relations:
            identity = (resolved[relation.source], resolved[relation.to])
            if identity in existing:
                continue
            metadata = relation_metadata(relation) | {
                "origin": data.origin,
                "import_id": import_id,
                "created_by": user.id,
                "schema_version": "1.0",
                "checksum": hashlib.sha256(data.content.encode()).hexdigest(),
                "import_name": report.document.metadata.name,
                "description": report.document.metadata.description,
                "external_reference": report.document.metadata.externalReference,
            }
            db.add(
                AssetRelationship(
                    relationship_type_id=relationship_type_id,
                    source_asset_id=identity[0],
                    target_asset_id=identity[1],
                    metadata_json=metadata,
                )
            )
            existing.add(identity)
        db.commit()
        report.import_id = import_id
        return report
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="The lineage changed concurrently. Validate and retry the import.",
        ) from None
    except Exception:
        db.rollback()
        raise


def manual_lineage(
    data: ManualLineageRequest, db: Session, user: User, *, publish: bool = False
) -> LineageValidation:
    # Manual selection uses internal IDs; external JSON continues to contain only technical URIs.
    assets = db.scalars(
        select(Asset)
        .options(joinedload(Asset.asset_type))
        .where(Asset.id.in_(data.asset_ids))
    ).all()
    if {asset.id for asset in assets} != set(data.asset_ids):
        raise HTTPException(422, "Select existing assets")
    identifiers = {f"marketplace-asset:{asset.id}": asset.id for asset in assets}
    document = {
        "version": "1.0",
        "metadata": {"name": data.name, "description": data.description},
        "assets": [
            {"uri": f"marketplace-asset:{asset.id}", "type": asset.asset_type.code}
            for asset in assets
        ],
        "relations": [
            {
                "from": f"marketplace-asset:{relation.source_asset_id}",
                "to": f"marketplace-asset:{relation.target_asset_id}",
                "type": "data_flow",
                "transformation": relation.transformation.model_dump()
                if relation.transformation
                else None,
            }
            for relation in data.relations
        ],
    }
    request = LineageImportRequest(content=json.dumps(document), origin="manual")
    operation = import_lineage if publish else validate_import
    return operation(request, db, user, manual_ids=identifiers)
