"""Use imported Unity Catalog Assets as the authoritative Soda selection scope."""

from collections import Counter
from dataclasses import dataclass
from urllib.parse import quote, unquote

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.soda.configuration import SodaConnectionOptions
from app.soda.schemas import SodaCatalogChoice, SodaUnityTarget
from app.source_systems.model import SourceSystem, SourceSystemConnection


@dataclass(frozen=True)
class SelectedCatalog:
    id: int
    target_id: int
    target_name: str
    locator: str
    prefix: str
    display_name: str

    @property
    def canonical_name(self) -> str:
        return unquote(self.locator.removeprefix(self.prefix))

    def choice(self, conflict: str | None = None) -> SodaCatalogChoice:
        return SodaCatalogChoice(
            id=self.id,
            name=self.canonical_name,
            normalized_name=normalize_name(self.canonical_name),
            locator=self.locator,
            available=conflict is None,
            conflict=conflict,
        )


def normalize_name(name: str) -> str:
    # Reserve equivalent names across connections, without changing exact provider path matching.
    return name.strip().casefold()


def _roots():
    return (
        select(
            Asset.id,
            Asset.name,
            Asset.source_system_id,
            Asset.external_qualified_name,
            SourceSystem.name.label("target_name"),
            SourceSystem.code,
        )
        .join(AssetType)
        .join(SourceSystem, Asset.source_system_id == SourceSystem.id)
        .join(SourceSystemConnection)
        .where(
            SourceSystem.is_active.is_(True),
            SourceSystemConnection.is_enabled.is_(True),
            SourceSystemConnection.connector_type == "unity_catalog",
            AssetType.code == "catalog",
            Asset.scan_eligible.is_(True),
            Asset.status.in_(("active", "deprecated")),
            Asset.external_qualified_name.is_not(None),
        )
    )


def _catalogs(
    db: Session,
    *,
    target_ids: set[int],
    catalog_ids: set[int] | None = None,
    lock: bool = False,
) -> dict[int, SelectedCatalog]:
    statement = _roots().where(Asset.source_system_id.in_(target_ids))
    if catalog_ids is not None:
        statement = statement.where(Asset.id.in_(catalog_ids))
    if lock:
        statement = statement.order_by(Asset.id).with_for_update(read=True, of=Asset)
    roots = {}
    for identity, name, target_id, locator, target_name, code in db.execute(statement):
        prefix = f"unity_catalog://{quote(code, safe='')}/"
        if target_id is None or locator is None or not locator.startswith(prefix):
            continue
        segment = locator.removeprefix(prefix)
        if (
            segment
            and "/" not in segment
            and quote(unquote(segment), safe="") == segment
        ):
            roots[identity] = SelectedCatalog(
                identity, target_id, target_name, locator, prefix, name
            )
    return roots


def unity_targets(db: Session) -> list[SodaUnityTarget]:
    counts = (
        _roots()
        .with_only_columns(
            Asset.source_system_id,
            func.count().label("catalog_count"),
            maintain_column_froms=True,
        )
        .group_by(Asset.source_system_id)
        .subquery()
    )
    return [
        SodaUnityTarget(id=identity, name=name, available_catalogs=count)
        for identity, name, count in db.execute(
            select(
                SourceSystem.id,
                SourceSystem.name,
                func.coalesce(counts.c.catalog_count, 0),
            )
            .join(SourceSystemConnection)
            .outerjoin(counts, counts.c.source_system_id == SourceSystem.id)
            .where(
                SourceSystem.is_active.is_(True),
                SourceSystemConnection.is_enabled.is_(True),
                SourceSystemConnection.connector_type == "unity_catalog",
            )
            .order_by(SourceSystem.name, SourceSystem.id)
        )
    ]


def choices(db: Session, target_id: int) -> list[SodaCatalogChoice]:
    if not any(target.id == target_id for target in unity_targets(db)):
        raise HTTPException(404, "This Unity Catalog connection is unavailable")
    catalogs = _catalogs(db, target_ids={target_id}).values()
    counts = Counter(normalize_name(c.canonical_name) for c in catalogs)
    return [
        catalog.choice(
            "The registry contains conflicting catalog names in this connection."
            if counts[normalize_name(catalog.canonical_name)] != 1
            else None
        )
        for catalog in sorted(
            catalogs, key=lambda c: (normalize_name(c.canonical_name), c.id)
        )
    ]


def selected_catalogs(
    options: SodaConnectionOptions,
    db: Session,
    *,
    strict: bool = False,
    lock: bool = False,
    expected: dict[str, str] | None = None,
) -> dict[int, SelectedCatalog]:
    # Saving serializes with connection changes, then holds selected Asset identities through commit.
    targets = options.target_connections or []
    target_ids = {target.source_system_id for target in targets}
    if lock:
        db.execute(
            select(SourceSystem.id)
            .where(SourceSystem.id.in_(target_ids))
            .order_by(SourceSystem.id)
            .with_for_update(of=SourceSystem)
        ).all()
    if strict:
        eligible = {target.id for target in unity_targets(db)}
        if missing := target_ids - eligible:
            raise HTTPException(
                422,
                {
                    "message": "Remove unavailable Unity Catalog connections.",
                    "connection_ids": sorted(missing),
                },
            )
    requested = {
        identity for target in targets for identity in target.selected_catalog_ids
    }
    rows = _catalogs(db, target_ids=target_ids, catalog_ids=requested, lock=lock)
    accepted: dict[int, SelectedCatalog] = {}
    names: dict[str, SelectedCatalog] = {}
    blocked: set[str] = set()
    registry_duplicates: dict[int, Counter[str]] = {}
    for target in targets:
        for identity in target.selected_catalog_ids:
            catalog = rows.get(identity)
            previous = (expected or {}).get(str(identity))
            if (
                catalog is None
                or catalog.target_id != target.source_system_id
                or (previous is not None and previous != catalog.locator)
            ):
                if strict:
                    raise HTTPException(
                        422,
                        {
                            "message": "A selected catalog is no longer available at its saved path. Remove it and select it again.",
                            "connection_ids": [target.source_system_id],
                            "catalog_ids": [identity],
                        },
                    )
                continue
            key = normalize_name(catalog.canonical_name)
            if strict:
                if target.source_system_id not in registry_duplicates:
                    registry_duplicates[target.source_system_id] = Counter(
                        normalize_name(row.canonical_name)
                        for row in _catalogs(
                            db, target_ids={target.source_system_id}
                        ).values()
                    )
                if registry_duplicates[target.source_system_id][key] != 1:
                    raise HTTPException(
                        422,
                        {
                            "message": f"Catalog {catalog.canonical_name!r} is ambiguous in {catalog.target_name}. Repair the catalog registry before selecting it.",
                            "catalog_name": catalog.canonical_name,
                            "connection_ids": [catalog.target_id],
                            "connection_names": [catalog.target_name],
                            "catalog_ids": [catalog.id],
                        },
                    )
            if other := names.get(key):
                if strict:
                    raise HTTPException(
                        422,
                        {
                            "message": f"Catalog {catalog.canonical_name!r} is already selected in {other.target_name}. Select it in only one connection.",
                            "catalog_name": catalog.canonical_name,
                            "connection_ids": [other.target_id, catalog.target_id],
                            "connection_names": [
                                other.target_name,
                                catalog.target_name,
                            ],
                            "catalog_ids": [other.id, catalog.id],
                        },
                    )
                accepted.pop(other.id, None)
                blocked.add(key)
            if key not in blocked:
                names[key] = catalog
                accepted[identity] = catalog
    return accepted
