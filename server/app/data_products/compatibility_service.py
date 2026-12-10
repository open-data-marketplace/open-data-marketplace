"""Assess exact current release promises against catalogue evidence."""

from collections.abc import Iterator
from copy import deepcopy
from datetime import datetime

from fastapi import HTTPException
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import String, case, func, literal, select, true
from sqlalchemy import column as sql_column
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.sql import Select

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.authorization.principal import ApplicationPrincipal, Principal
from app.connectors.models import DiscoveryEnumeration, complete_column_population
from app.core.database.timestamps import preserve_updated_at
from app.core.database.types import JSON
from app.data_products.compatibility_model import (
    CompatibilityStatus,
    ProductCompatibilityAssessment,
)
from app.data_products.compatibility_schemas import (
    ProductCompatibilityResponse,
    SourceCompatibilityAssessment,
)
from app.data_products.declaration_errors import DeclarationIssue, pointer
from app.data_products.model import DataProduct, DataProductRelease
from app.data_products.publication_schemas import ReleaseChange
from app.data_products.release_compatibility import (
    compare_release,
    normalize_schema_facts,
)
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.telemetry import measured_phase


def issue(message: str, path: str = "/") -> DeclarationIssue:
    # Missing scan evidence is uncertainty, never proof that an interface disappeared.
    return DeclarationIssue(
        code="SCAN_COMPATIBILITY_UNKNOWN", path=path, message=message
    )


def source_ids(
    snapshot: dict[str, JsonValue], assets: dict[int, Asset]
) -> dict[str, int | None]:
    # Modern releases retain source identity even after an Asset has disappeared.
    elements, identities = snapshot.get("elements"), snapshot.get("asset_identities")
    result: dict[str, int | None] = {}
    for name, value in elements.items() if isinstance(elements, dict) else []:
        identity = identities.get(name) if isinstance(identities, dict) else None
        source = (
            identity.get("source_system_id") if isinstance(identity, dict) else None
        )
        identifier = value.get("asset_id") if isinstance(value, dict) else None
        asset = assets.get(identifier) if isinstance(identifier, int) else None
        result[name] = (
            source
            if isinstance(source, int)
            else asset.source_system_id
            if asset
            else None
        )
    return result


def source_snapshot(
    snapshot: dict[str, JsonValue], names: set[str]
) -> dict[str, JsonValue]:
    # Compare each source independently; one successful source cannot certify another.
    result = deepcopy(snapshot)
    elements = snapshot.get("elements")
    selected = (
        {name: value for name, value in elements.items() if name in names}
        if isinstance(elements, dict)
        else {}
    )
    result["elements"] = selected
    identifiers = {
        identifier
        for value in selected.values()
        if isinstance(value, dict)
        and isinstance(identifier := value.get("asset_id"), int)
    }
    edges = snapshot.get("relationships")
    result["relationships"] = (
        [
            edge
            for edge in edges
            if isinstance(edge, dict)
            and edge.get("source_asset_id") in identifiers
            and edge.get("target_asset_id") in identifiers
        ]
        if isinstance(edges, list)
        else None
    )
    for field in ("column_populations", "asset_identities"):
        values = snapshot.get(field)
        if isinstance(values, dict):
            result[field] = {
                name: value for name, value in values.items() if name in names
            }
    # Upstream declarations are not output schema promises and retain their publication checks.
    result["inputs"] = {}
    return result


def covered(name: str, kind: str, enumerations: list[DiscoveryEnumeration]) -> bool:
    # A specific failed population overrides a broader completed namespace.
    applicable = [
        item
        for item in enumerations
        if kind in item.asset_type_codes
        and (
            item.container_identity is None
            or name.startswith(item.container_identity + "/")
        )
    ]
    if not applicable:
        return False
    depth = max(len(item.container_identity or "") for item in applicable)
    return all(
        item.status == "complete"
        for item in applicable
        if len(item.container_identity or "") == depth
    )


def observed_snapshot(
    baseline: dict[str, JsonValue],
    run: SourceSystemSyncRun,
    db: Session,
    enumerations: list[DiscoveryEnumeration],
) -> tuple[dict[str, JsonValue], list[DeclarationIssue]]:
    # Reconstruct today's source interface without using publication's all-or-nothing gate.
    current = deepcopy(baseline)
    elements = TypeAdapter(dict[str, dict[str, JsonValue]]).validate_python(
        baseline.get("elements", {})
    )
    live: dict[str, JsonValue] = {}
    warnings: list[DeclarationIssue] = []
    assets: dict[int, Asset] = {}
    inferred = baseline.get("inferred_elements")
    inferred_names = (
        set(value for value in inferred if isinstance(value, str))
        if isinstance(inferred, list)
        else set()
    )
    explicit = {
        value.get("asset_id"): name
        for name, value in elements.items()
        if name not in inferred_names
    }
    populations: dict[str, JsonValue] = {}

    def observe(name: str, value: dict[str, JsonValue], asset: Asset | None) -> None:
        # Only this run's positive observations or authoritative absence can change a promise.
        locator, kind = str(value.get("qualified_name", "")), str(value.get("kind", ""))
        if asset is None or asset.status == "missing":
            if covered(locator, kind, enumerations):
                return
        if (
            asset is None
            or not asset.scan_eligible
            or asset.last_seen_at != run.started_at
        ):
            live[name] = deepcopy(value)
            warnings.append(
                issue(
                    "The expected Asset was not observed in this scan",
                    "/elements/" + name,
                )
            )
            return
        assets[asset.id] = asset
        owner = (asset.metadata_json or {}).get("_source_sync")
        observation = (
            owner.get("schema_observation") if isinstance(owner, dict) else None
        )
        metadata = observation.get("facts") if isinstance(observation, dict) else None
        if not isinstance(metadata, dict):
            metadata = {}
            warnings.append(
                issue("Fresh schema facts are unavailable", "/elements/" + name)
            )
        live[name] = {
            **value,
            "qualified_name": asset.external_qualified_name,
            "catalog_name": asset.name,
            "kind": asset.asset_type.code,
            "description": value.get("description"),
            "attributes": {},
            "metadata": normalize_schema_facts(metadata),
        }

    for name, value in elements.items():
        identifier = value.get("asset_id")
        asset = (
            db.get(
                Asset, identifier, execution_options={"include_excluded_assets": True}
            )
            if isinstance(identifier, int)
            else None
        )
        observe(name, value, asset)
        if value.get("kind") not in {"table", "view"} or name in inferred_names:
            continue
        if baseline.get("snapshot_version") != 2:
            # Historical shallow releases never proved which additional columns were promised.
            warnings.append(
                issue(
                    "Historical complete column-population evidence is unavailable",
                    "/column_populations/" + name,
                )
            )
            continue
        # Current-generation population evidence is preloaded with the release's other bounded inputs.
        generation_complete = True
        if db.info.get("compatibility_staged_generation"):
            generation_complete = asset is not None and asset.id in db.info.get(
                "compatibility_complete_populations", set()
            )
        population_complete = (
            generation_complete
            and asset is not None
            and asset.last_seen_at == run.started_at
            and complete_column_population(
                asset.external_qualified_name or "", enumerations
            )
        )
        populations[name] = {
            "state": "complete" if population_complete else "unknown",
            "columns": [],
        }
        if not population_complete:
            warnings.append(
                issue(
                    "The table's complete column population was not observed",
                    "/column_populations/" + name,
                )
            )
        if asset is None:
            continue
        # New direct columns must participate, including those never declared as memberships.
        children = (
            db.info["compatibility_children"].get(asset.id, [])
            if "compatibility_children" in db.info
            else db.scalars(
                select(Asset)
                .join(AssetRelationship, AssetRelationship.target_asset_id == Asset.id)
                .join(AssetRelationshipType)
                .where(
                    AssetRelationship.source_asset_id == asset.id,
                    AssetRelationshipType.code == "contains",
                    AssetRelationshipType.is_active.is_(True),
                    Asset.source_system_id == run.source_system_id,
                )
                .execution_options(include_excluded_assets=True)
            )
        )
        for column in children:
            if (
                column.asset_type.code != "column"
                or column.last_seen_at != run.started_at
                or not column.scan_eligible
            ):
                continue
            key = explicit.get(
                column.id, f"{name.split('/', 1)[0]}//{asset.id}/{column.id}"
            )
            if key not in elements:
                observe(
                    key,
                    {
                        "asset_id": column.id,
                        "kind": "column",
                        "parent": name.split("/", 1)[-1],
                        "qualified_name": column.external_qualified_name,
                        "catalog_name": column.name,
                        "description": column.description,
                    },
                    column,
                )
                inferred_names.add(key)

    current["elements"] = live
    if baseline.get("snapshot_version") == 2:
        for name, population in populations.items():
            if isinstance(population, dict):
                population["scope"] = "eligible_direct_catalogue_columns"
                population["columns"] = [
                    key
                    for key, value in live.items()
                    if isinstance(value, dict)
                    and value.get("kind") == "column"
                    and value.get("parent") == name.split("/", 1)[-1]
                    and key.split("/", 1)[0] == name.split("/", 1)[0]
                ]
        current["column_populations"] = populations
    current["inferred_elements"] = [name for name in sorted(inferred_names)]
    # Retain unobserved edges as unknown; observed endpoints use actual current containment/constraints.
    old_edges = baseline.get("relationships")
    relationships: list[JsonValue] = (
        [
            edge
            for edge in old_edges
            if isinstance(edge, dict)
            and (
                edge.get("source_asset_id") not in assets
                or edge.get("target_asset_id") not in assets
            )
            and any(
                isinstance(value, dict)
                and value.get("asset_id") == edge.get("source_asset_id")
                for value in live.values()
            )
            and any(
                isinstance(value, dict)
                and value.get("asset_id") == edge.get("target_asset_id")
                for value in live.values()
            )
        ]
        if isinstance(old_edges, list)
        else []
    )
    if assets:
        edges = db.execute(
            select(AssetRelationship, AssetRelationshipType)
            .join(AssetRelationshipType)
            .where(
                AssetRelationship.source_asset_id.in_(assets),
                AssetRelationship.target_asset_id.in_(assets),
            )
            .order_by(AssetRelationship.id)
            .limit(12001)
        ).all()
        if len(edges) > 12000:
            return deepcopy(baseline), [
                issue("Compatibility relationship evidence exceeds the bounded limit")
            ]
        for edge, kind in edges:
            relationships.append(
                {
                    "type": kind.code,
                    "source_asset_id": edge.source_asset_id,
                    "target_asset_id": edge.target_asset_id,
                    "metadata": edge.metadata_json,
                }
            )
    current["relationships"] = relationships
    return current, warnings


def classify(
    release: DataProductRelease,
    baseline: dict[str, JsonValue],
    current: dict[str, JsonValue],
    warnings: list[DeclarationIssue],
) -> tuple[CompatibilityStatus, list[ReleaseChange], list[DeclarationIssue]]:
    # Publication version-policy blockers do not decide the health of an existing release.
    report = compare_release(
        baseline,
        current,
        requested=release.version,
        compared=None,
    )
    warnings = [
        *warnings,
        *(
            item
            for item in report.warnings
            if item.code != "PHYSICAL_RUNTIME_UNVERIFIED"
        ),
    ]
    status: CompatibilityStatus = (
        "broken"
        if any(item.category == "breaking" for item in report.changes)
        else "unknown"
        if warnings or any(item.category == "unknown" for item in report.changes)
        else "compatible"
    )
    return status, report.changes, warnings


def assess_bundle_availability(
    baseline: dict[str, JsonValue],
    assets: dict[int, Asset],
    run: SourceSystemSyncRun,
    db: Session,
    enumerations: list[DiscoveryEnumeration],
) -> tuple[CompatibilityStatus, list[ReleaseChange], list[DeclarationIssue]] | None:
    # Successful Files API listings describe immediate children of an exact path.
    # Completeness of the metastore's visible catalog and volume lists is separate.
    from app.data_products import okf_assets

    findings: list[ReleaseChange] = []
    warnings: list[DeclarationIssue] = []
    observed_scope = False
    eligible_ids = set(
        db.scalars(select(Asset.id).where(Asset.id.in_(assets), okf_assets.eligible()))
    )
    elements = TypeAdapter(dict[str, dict[str, JsonValue]]).validate_python(
        baseline.get("elements", {})
    )
    for name, binding in elements.items():
        locator = binding.get("qualified_name")
        identifier = binding.get("asset_id")
        if not isinstance(locator, str) or not isinstance(identifier, int):
            warnings.append(issue("The published OKF bundle identity is unavailable"))
            continue
        path = pointer(("elements", name))
        asset = assets.get(identifier)
        observed = (
            asset is not None
            and asset.last_seen_at == run.started_at
            and asset.external_qualified_name == locator
        )
        listings = [
            row
            for row in enumerations
            if row.container_identity
            and ":volume:" in row.container_identity
            and "directory" in row.asset_type_codes
            and (
                row.container_identity == locator
                or locator.startswith(row.container_identity + "/")
            )
        ]
        if observed:
            # Missing markers are breaking only after the bundle's own listing finished.
            listings = [row for row in listings if row.container_identity == locator]
        observed_scope |= observed or bool(listings)
        if observed and identifier in eligible_ids:
            continue
        depth = max((len(row.container_identity or "") for row in listings), default=0)
        authoritative = bool(listings) and all(
            row.status == "complete"
            or (row.status == "limited" and row.diagnostic == "visibility_unverified")
            for row in listings
            if len(row.container_identity or "") == depth
        )
        if authoritative and (asset is None or asset.scan_eligible):
            findings.append(
                ReleaseChange(
                    code="OKF_BUNDLE_MARKERS_MISSING"
                    if observed
                    else "OKF_BUNDLE_UNAVAILABLE",
                    path=path,
                    category="breaking",
                    scope="catalog_evidence",
                    before=locator,
                )
            )
        else:
            warnings.append(
                issue(
                    "The published OKF bundle could not be verified in this scan", path
                )
            )
    if not observed_scope:
        return None
    status: CompatibilityStatus = (
        "broken" if findings else "unknown" if warnings else "compatible"
    )
    warnings.append(
        DeclarationIssue(
            code="OKF_CONTENT_NOT_ASSESSED",
            path="/",
            message="This check verifies published OKF bundle availability and marker presence. "
            "It does not assess knowledge content or producer validation evidence.",
        )
    )
    return status, findings, warnings


def latest_assessments(
    release_id: int, db: Session, *, lock: bool = False
) -> dict[int, ProductCompatibilityAssessment]:
    # Historical assessments remain available; only each source's latest result drives current health.
    result: dict[int, ProductCompatibilityAssessment] = {}
    latest = (
        select(func.max(ProductCompatibilityAssessment.id))
        .where(ProductCompatibilityAssessment.release_id == release_id)
        .group_by(ProductCompatibilityAssessment.source_system_id)
    )
    query = select(ProductCompatibilityAssessment).where(
        ProductCompatibilityAssessment.id.in_(latest)
    )
    if lock:
        # A Product lock can follow another Source's commit: use current reads, not an older scan snapshot.
        query = query.with_for_update().execution_options(populate_existing=True)
    for assessment in db.scalars(query.order_by(ProductCompatibilityAssessment.id)):
        result[assessment.source_system_id] = assessment
    return result


def _update_status(
    db: Session,
    product: DataProduct,
    version: str,
    status: CompatibilityStatus,
    checked_at: datetime,
) -> None:
    # Persist evidence normally, then update health without changing business timestamps.
    db.flush()
    product.compatibility_status = status
    product.compatibility_version = version
    product.compatibility_checked_at = checked_at
    flag_modified(product, "last_updated")
    with preserve_updated_at(db):
        db.flush()


def released_source_outputs(source_id: int):
    # Match the release's promised Asset IDs, not its mutable links or a name shared by other Assets.
    snapshot = DataProductRelease.schema_snapshot["elements"]
    elements = (
        func.jsonb_each(
            case(
                (func.jsonb_typeof(snapshot) == "object", snapshot),
                else_=literal({}, type_=JSON),
            )
        )
        .table_valued(sql_column("key", String), sql_column("value", JSON))
        .lateral()
    )
    assets = Asset.__table__
    return (
        select(
            DataProductRelease.id,
            elements.c.key,
            elements.c.value,
            assets.c.id.label("asset_id"),
        )
        .select_from(DataProductRelease)
        .join(elements, true())
        .join(assets, elements.c.value["asset_id"] == func.to_jsonb(assets.c.id))
        .where(assets.c.source_system_id == source_id)
    )


def assess_source_removal(
    source_id: int,
    db: Session,
    *,
    checked_at: datetime,
    confirmed_ids: Select[int] | None = None,
) -> None:
    # A branch decision applies to the reviewed Assets rather than every output from this Source.
    removed = released_source_outputs(source_id)
    if confirmed_ids is not None:
        removed = removed.where(Asset.__table__.c.id.in_(confirmed_ids))
    affected = removed.where(
        DataProductRelease.data_product_id == DataProduct.id,
        DataProductRelease.version == DataProduct.current_published_version,
    ).exists()
    after_id = 0
    while products := list(
        db.scalars(
            select(DataProduct)
            .where(
                DataProduct.id > after_id, DataProduct.status == "published", affected
            )
            .order_by(DataProduct.id)
            .limit(100)
            .with_for_update(of=DataProduct)
            .execution_options(populate_existing=True)
        )
    ):
        for product in products:
            # Recheck the version under the Product lock so concurrent publication cannot receive stale findings.
            version = product.current_published_version
            if version is None:
                continue
            outputs = db.execute(
                removed.where(
                    DataProductRelease.data_product_id == product.id,
                    DataProductRelease.version == version,
                ).order_by(removed.selected_columns.key)
            ).all()
            if not outputs:
                continue
            previous = (
                latest_assessments(outputs[0][0], db).get(source_id)
                if confirmed_ids is not None
                else None
            )
            replaced = {pointer(("elements", row[1])) for row in outputs}
            retained = (
                [
                    finding
                    for finding in previous.findings
                    if isinstance(finding, dict) and finding.get("path") not in replaced
                ]
                if previous is not None and previous.status == "broken"
                else []
            )
            db.add(
                ProductCompatibilityAssessment(
                    release_id=outputs[0][0],
                    source_system_id=source_id,
                    scan_run_id=None,
                    status="broken",
                    findings=[
                        *retained,
                        *(
                            ReleaseChange(
                                code=(
                                    "SOURCE_SYSTEM_OUTPUT_REMOVED"
                                    if confirmed_ids is None
                                    else "SOURCE_OUTPUT_REMOVAL_CONFIRMED"
                                ),
                                path=pointer(("elements", name)),
                                category="breaking",
                                scope="catalog_evidence",
                                before=output,
                            ).model_dump(mode="json")
                            for _, name, output, _ in outputs
                        ),
                    ],
                    warnings=[],
                )
            )
            _update_status(db, product, version, "broken", checked_at)
        after_id = products[-1].id


def _references_source(
    snapshot: dict[str, JsonValue], source_id: int, db: Session
) -> bool:
    # Immutable source assertions select modern releases without loading or locking unrelated Assets.
    elements = snapshot.get("elements")
    identities = snapshot.get("asset_identities")
    legacy: list[int] = []
    for name, value in elements.items() if isinstance(elements, dict) else []:
        identity = identities.get(name) if isinstance(identities, dict) else None
        reported = (
            identity.get("source_system_id") if isinstance(identity, dict) else None
        )
        if isinstance(reported, int):
            if reported == source_id:
                return True
        elif isinstance(value, dict) and isinstance(
            identifier := value.get("asset_id"), int
        ):
            legacy.append(identifier)
    for offset in range(0, len(legacy), 500):
        # Older releases use retained Asset identities, with bounded parameter lists and no governance cache.
        if (
            db.scalar(
                select(Asset.id)
                .where(
                    Asset.source_system_id == source_id,
                    Asset.id.in_(legacy[offset : offset + 500]),
                )
                .limit(1)
                .execution_options(include_excluded_assets=True)
            )
            is not None
        ):
            return True
    return False


def _affected_products(source_id: int, db: Session) -> Iterator[int]:
    # Keyset pages bound candidate memory; only affected current releases proceed to Product locking.
    cursor: int | None = None
    while True:
        rows = db.execute(
            select(DataProduct.id, DataProductRelease.schema_snapshot)
            .join(
                DataProductRelease,
                (DataProductRelease.data_product_id == DataProduct.id)
                & (DataProductRelease.version == DataProduct.current_published_version),
            )
            .where(
                true() if cursor is None else DataProduct.id > cursor,
                DataProduct.current_published_version.is_not(None),
            )
            .order_by(DataProduct.id)
            .limit(100)
        ).all()
        if not rows:
            return
        for identifier, snapshot in rows:
            cursor = identifier
            if _references_source(snapshot, source_id, db):
                yield identifier


@measured_phase("compatibility")
def assess_completed_scan(
    run: SourceSystemSyncRun, db: Session, enumerations: list[DiscoveryEnumeration]
) -> None:
    # Terminal metadata and assessments commit together, so completed scans never lose their follow-up.
    if run.job_kind != "sync":
        return
    db.flush()
    # Candidate selection precedes locks; the existing current-release reread below remains authoritative.
    for identifier in _affected_products(run.source_system_id, db):
        assess_product(run, db, enumerations, identifier)


def assess_product(
    run: SourceSystemSyncRun,
    db: Session,
    enumerations: list[DiscoveryEnumeration],
    identifier: int,
) -> int | None:
    # A current locked release is the smallest indivisible semantic assessment; no unrelated release is locked.
    product = db.scalars(
        select(DataProduct)
        .where(DataProduct.id == identifier)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    release = db.scalar(
        select(DataProductRelease)
        .where(
            DataProductRelease.data_product_id == product.id,
            DataProductRelease.version == product.current_published_version,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if release is None:
        return None
    raw_elements = release.schema_snapshot.get("elements")
    identifiers = (
        [
            value["asset_id"]
            for value in raw_elements.values()
            if isinstance(value, dict) and isinstance(value.get("asset_id"), int)
        ]
        if isinstance(raw_elements, dict)
        else []
    )
    if len(identifiers) > 12000:
        raise ValueError("Compatibility release evidence exceeds its bounded unit")
    assets = {
        asset.id: asset
        for asset in db.scalars(
            select(Asset)
            .where(Asset.id.in_(identifiers))
            .options(selectinload(Asset.asset_type))
            .execution_options(include_excluded_assets=True, populate_existing=True)
        )
    }
    sources = source_ids(release.schema_snapshot, assets)
    names = {name for name, source in sources.items() if source == run.source_system_id}
    from app.unity_catalog.sync.enumeration_evidence import compact, for_locators

    if compact(run):
        # Resolve only this locked release's exact baseline/current locators, including inferred children.
        elements = release.schema_snapshot.get("elements", {})
        locators = (
            [
                str(value.get("qualified_name", ""))
                for value in elements.values()
                if isinstance(value, dict)
            ]
            if isinstance(elements, dict)
            else []
        )
        locators.extend(
            asset.external_qualified_name
            for asset in assets.values()
            if asset.source_system_id == run.source_system_id
            and asset.external_qualified_name
        )
        enumerations = for_locators(db, run, locators)

    if not names:
        return None
    latest = latest_assessments(release.id, db, lock=True)
    # Repeated completion of the same scan must not append duplicate evidence.
    if (
        db.scalar(
            select(ProductCompatibilityAssessment.id)
            .where(
                ProductCompatibilityAssessment.release_id == release.id,
                ProductCompatibilityAssessment.scan_run_id == run.id,
            )
            .limit(1)
        )
        is not None
    ):
        return release.id
    baseline = source_snapshot(release.schema_snapshot, names)
    if product.data_format == "unstructured":
        availability = assess_bundle_availability(
            baseline, assets, run, db, enumerations
        )
        if availability is None:
            return None
        state, findings, warnings = availability
    else:
        # Preload the bounded release's direct columns once; wide live populations become unknown, never false recovery.
        parents = [
            a.id
            for a in assets.values()
            if a.asset_type.code in {"table", "view"}
            and a.source_system_id == run.source_system_id
        ]
        children = (
            db.execute(
                select(AssetRelationship.source_asset_id, Asset)
                .join(Asset, Asset.id == AssetRelationship.target_asset_id)
                .join(
                    AssetRelationshipType,
                    AssetRelationshipType.id == AssetRelationship.relationship_type_id,
                )
                .where(
                    AssetRelationship.source_asset_id.in_(parents),
                    AssetRelationshipType.code == "contains",
                    AssetRelationshipType.is_active.is_(True),
                    Asset.source_system_id == run.source_system_id,
                )
                .options(selectinload(Asset.asset_type))
                .order_by(Asset.id)
                .limit(12001)
                .execution_options(include_excluded_assets=True)
            ).all()
            if parents
            else []
        )
        if len(children) > 12000:
            current, warnings = (
                deepcopy(baseline),
                [
                    issue(
                        "Live compatibility column population exceeds the bounded evidence limit"
                    )
                ],
            )
        else:
            preload: dict[int, list[Asset]] = {key: [] for key in parents}
            for parent, child in children:
                preload[parent].append(child)
            from app.source_systems.scan_model import DiscoveredContainer
            from app.unity_catalog.sync.staging_model import StagedDiscovery

            staged = db.get(StagedDiscovery, run.id)
            db.info["compatibility_children"] = preload
            db.info["compatibility_staged_generation"] = bool(
                staged and staged.finalization
            )
            db.info["compatibility_complete_populations"] = (
                set(
                    db.scalars(
                        select(DiscoveredContainer.imported_asset_id).where(
                            DiscoveredContainer.source_system_id
                            == run.source_system_id,
                            DiscoveredContainer.imported_asset_id.in_(parents),
                            DiscoveredContainer.discovery_run_id == run.id,
                            DiscoveredContainer.enumeration_complete.is_(True),
                        )
                    )
                )
                if staged is not None
                and staged.finalization.get("reconciled")
                and staged.finalization.get("coverage_completed")
                else set()
            )
            try:
                current, warnings = observed_snapshot(baseline, run, db, enumerations)
            finally:
                for key in (
                    "compatibility_children",
                    "compatibility_staged_generation",
                    "compatibility_complete_populations",
                ):
                    db.info.pop(key, None)
        state, findings, warnings = classify(release, baseline, current, warnings)
    prior = latest.get(run.source_system_id)
    if state == "unknown" and prior is not None and prior.status == "broken":
        # Recovery needs complete matching evidence, not a partial scan that stopped seeing the break.
        state = "broken"
        findings.extend(
            TypeAdapter(list[ReleaseChange]).validate_python(prior.findings)
        )
        warnings.append(
            issue("Earlier breaking findings remain until recovery is fully verified")
        )
    assessment = ProductCompatibilityAssessment(
        release_id=release.id,
        source_system_id=run.source_system_id,
        scan_run_id=run.id,
        status=state,
        findings=[item.model_dump(mode="json") for item in findings],
        warnings=[item.model_dump(mode="json") for item in warnings],
    )
    db.add(assessment)
    latest[run.source_system_id] = assessment
    required = set(sources.values())
    status: CompatibilityStatus = (
        "broken"
        if any(item.status == "broken" for item in latest.values())
        else "compatible"
        if None not in required
        and required <= latest.keys()
        and all(item.status == "compatible" for item in latest.values())
        else "unknown"
    )
    from app.assets.service import _utcnow

    _update_status(db, product, release.version, status, run.completed_at or _utcnow())
    return release.id


def read_compatibility(
    product_id: int, db: Session, actor: Principal
) -> ProductCompatibilityResponse:
    # Apply the same live-evidence boundary as the existing drift endpoint.
    from app.data_products.publication_service import readable_product

    if isinstance(actor, ApplicationPrincipal):
        raise HTTPException(
            403,
            "Applications may retrieve stored releases, not live compatibility evidence",
        )
    product = readable_product(product_id, db, actor)
    release = product.current_published_release
    sources = latest_assessments(release.id, db) if release is not None else {}
    return ProductCompatibilityResponse(
        data_product_id=product.id,
        version=product.current_published_version,
        status=product.compatibility_status,
        checked_at=product.compatibility_checked_at,
        sources=[
            SourceCompatibilityAssessment.model_validate(sources[key])
            for key in sorted(sources)
        ],
    )
