"""Resolve requested Product projections using real mappings and typed containment."""

from dataclasses import dataclass

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.classifications import repository as classification_repository
from app.classifications.definitions import ClassificationTargetType
from app.classifications.schemas import TargetReference
from app.classifications.service import calculate, load_graph
from app.data_products.model import DataProductAsset
from app.data_use_contracts.native_types import asset_batches
from app.data_use_contracts.policy_validation_errors import invalid
from app.data_use_contracts.product_membership import ProductMembership
from app.data_use_contracts.revision_schemas import ClassificationCode


@dataclass(frozen=True)
class RequestedTable:
    # Every column remains attached to its selected Product and actual containing table.
    data_product_id: int
    table: Asset
    columns: tuple[Asset, ...]


def related(db: Session, ids: set[int]) -> set[int]:
    # Only visible containment edges extend the physical scope, never lineage links.
    return {
        target
        for batch in asset_batches(ids)
        for target in db.scalars(
            select(AssetRelationship.target_asset_id)
            .join(AssetRelationshipType)
            .where(
                AssetRelationship.source_asset_id.in_(batch),
                AssetRelationshipType.code == "contains",
            )
        )
    }


def nearest_tables(membership: ProductMembership, column: Asset) -> set[int]:
    # A nested column must reach one actual containing table, rather than guessing from a display name.
    frontier, seen, found = {column.id}, {column.id}, set()
    while frontier:
        candidates = {
            parent for child in frontier for parent in membership.parents[child]
        }
        if candidates & seen:
            raise invalid(
                "ASSET_HIERARCHY",
                f"assets/{column.id}",
                "Resolve cyclic or ambiguous containment before requesting this column",
            )
        seen.update(candidates)
        found.update(candidates & membership.tables)
        frontier = candidates - membership.tables
        if len(seen) > 10000:
            raise invalid(
                "ASSET_HIERARCHY",
                "assets",
                "Requested containment exceeds supported limits",
            )
    return found


def requested_tables(db: Session, product_ids: set[int]) -> list[RequestedTable]:
    # A Product request selects its mapped table/namespace descendants, or explicitly mapped columns.
    mappings = list(
        db.execute(
            select(DataProductAsset.data_product_id, Asset)
            .join(Asset, Asset.id == DataProductAsset.asset_id)
            .where(DataProductAsset.data_product_id.in_(product_ids))
            # Retained Product links must be checked, never silently dropped from consumer intent.
            .execution_options(include_excluded_assets=True)
        )
    )
    membership = ProductMembership(db)
    membership.load(
        {root.id for _, root in mappings if root.asset_type.code == "column"}
    )
    selections: dict[tuple[int, int], set[int] | None] = {}
    for product_id, root in mappings:
        if not root.scan_eligible or root.status in {"archived", "missing"}:
            raise invalid(
                "ASSET_UNAVAILABLE",
                f"assets/{root.id}",
                "Requested Product contains an unavailable mapped Asset",
            )
        if root.asset_type.code == "column":
            parents = nearest_tables(membership, root)
            if len(parents) != 1:
                raise invalid(
                    "COLUMN_MEMBERSHIP",
                    f"assets/{root.id}",
                    "Requested column requires one unambiguous containing table",
                )
            key = (product_id, next(iter(parents)))
            if key not in selections:
                selections[key] = set()
            selected = selections[key]
            if selected is not None:
                selected.add(root.id)
            continue
        frontier, seen = {root.id}, set()
        while frontier:
            assets = list(db.scalars(select(Asset).where(Asset.id.in_(frontier))))
            seen.update(frontier)
            traverse = set()
            for asset in assets:
                if asset.status in {"archived", "missing"}:
                    raise invalid(
                        "ASSET_UNAVAILABLE",
                        f"assets/{asset.id}",
                        "Refresh unavailable requested metadata before submission",
                    )
                if asset.asset_type.code in {"table", "view"}:
                    selections[(product_id, asset.id)] = None
                else:
                    traverse.add(asset.id)
            following = related(db, traverse)
            if following & seen or len(seen) > 10000:
                raise invalid(
                    "ASSET_HIERARCHY",
                    "assets",
                    "Resolve cyclic or oversized requested containment",
                )
            frontier = following
    if {product for product, _table in selections} != product_ids:
        raise invalid(
            "REQUESTABLE_SCOPE",
            "data_product_ids",
            "Every requested Product must contain mapped requestable table/column metadata",
        )
    if len(selections) > 500:
        raise invalid(
            "REQUESTABLE_SCOPE",
            "data_product_ids",
            "A request supports at most 500 tables",
        )
    membership.load({table_id for _, table_id in selections})
    result = []
    for (product_id, table_id), projection in sorted(selections.items()):
        table = db.get(Asset, table_id)
        assert table is not None
        if not membership.belongs(table_id, product_id):
            # Column-only mappings can establish their own Product without assigning their entire parent table.
            if projection is None or membership.accountable_products(table_id):
                raise invalid(
                    "PRODUCT_MEMBERSHIP",
                    f"assets/{table_id}",
                    "Table has missing or ambiguous Product accountability",
                )
        frontier, seen, columns = {table_id}, {table_id}, {}
        while frontier:
            following = related(db, frontier)
            if following & seen or len(seen) > 10000:
                raise invalid(
                    "ASSET_HIERARCHY",
                    f"assets/{table_id}",
                    "Resolve cyclic or oversized table containment",
                )
            seen.update(following)
            frontier = set()
            # Load siblings together, but retain the existing checks in traversal order.
            children = [
                child
                for batch in asset_batches(following)
                for child in db.scalars(
                    select(Asset)
                    .options(joinedload(Asset.asset_type))
                    .where(Asset.id.in_(batch))
                )
            ]
            membership.load(
                {
                    child.id
                    for child in children
                    if child.asset_type.code == "column"
                    and (projection is None or child.id in projection)
                }
            )
            for asset in children:
                if asset.asset_type.code in {"table", "view"}:
                    raise invalid(
                        "TABLE_MEMBERSHIP",
                        f"assets/{table_id}",
                        "A requested table cannot contain another table",
                    )
                if asset.asset_type.code == "column":
                    if projection is None or asset.id in projection:
                        if asset.status in {"archived", "missing"} or nearest_tables(
                            membership, asset
                        ) != {table_id}:
                            raise invalid(
                                "COLUMN_MEMBERSHIP",
                                f"assets/{asset.id}",
                                "Requested column is unavailable or has ambiguous table membership",
                            )
                        if not membership.belongs(asset.id, product_id):
                            raise invalid(
                                "PRODUCT_MEMBERSHIP",
                                f"assets/{asset.id}",
                                "Column must belong to the selected Product",
                            )
                        columns[asset.id] = asset
                frontier.add(asset.id)
        if not columns or (projection is not None and set(columns) != projection):
            raise invalid(
                "REQUESTABLE_SCOPE",
                f"assets/{table_id}",
                "Discover all requested column metadata before submission",
            )
        result.append(
            RequestedTable(
                product_id, table, tuple(columns[key] for key in sorted(columns))
            )
        )
    if sum(len(table.columns) for table in result) > 2000:
        raise invalid(
            "REQUESTABLE_SCOPE",
            "data_product_ids",
            "A request supports at most 2000 columns",
        )
    return result


def effective_codes(
    db: Session,
    asset_ids: set[int],
    target_type: ClassificationTargetType = ClassificationTargetType.DATA_ASSET,
) -> dict[int, ClassificationCode]:
    # Reuse the shared inheritance engine; return obligations only, without disclosing private origin identities.
    targets = {
        TargetReference(target_type=target_type, target_id=identity)
        for identity in asset_ids
    }
    nodes, edges = load_graph(db, targets, reverse=True)
    resolved = calculate(
        nodes, edges, classification_repository.direct_assignments(db, nodes)
    )
    adapter = TypeAdapter(ClassificationCode)
    return {
        target.target_id: adapter.validate_python(resolved[target].level.code)
        for target in targets
    }
