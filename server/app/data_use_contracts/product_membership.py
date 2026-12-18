"""Containment and Product accountability evidence for one contract check."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.data_products.model import DataProductAsset
from app.data_use_contracts.native_types import asset_batches


class ProductMembership:
    def __init__(self, db: Session) -> None:
        # Keep evidence local to this pass so later reviews see changed mappings.
        self.db = db
        self.parents: dict[int, set[int]] = {}
        self.tables: set[int] = set()
        self._direct: dict[int, set[int]] = {}
        self._families: dict[int, int] = {}

    def load(self, asset_ids: set[int]) -> None:
        # Fetch each reachable ancestor once, including namespaces above tables and views.
        frontier = asset_ids - self.parents.keys()
        while frontier:
            following: set[int] = set()
            for batch in asset_batches(frontier):
                for identity in batch:
                    self.parents[identity] = set()
                # The composite foreign key binds each mapping to its actual Product Family.
                for identity, product, family in self.db.execute(
                    select(
                        DataProductAsset.asset_id,
                        DataProductAsset.data_product_id,
                        DataProductAsset.family_id,
                    ).where(DataProductAsset.asset_id.in_(batch))
                ):
                    self._direct.setdefault(identity, set()).add(product)
                    self._families[product] = family

                # Use ORM relationships so excluded and retired endpoints remain invisible.
                for child, parent, kind in self.db.execute(
                    select(
                        AssetRelationship.target_asset_id,
                        AssetRelationship.source_asset_id,
                        AssetType.code,
                    )
                    .select_from(AssetRelationship)
                    .join(AssetRelationship.relationship_type)
                    .join(AssetRelationship.source_asset)
                    .join(Asset.asset_type)
                    .where(
                        AssetRelationship.target_asset_id.in_(batch),
                        AssetRelationshipType.code == "contains",
                    )
                ):
                    self.parents[child].add(parent)
                    following.add(parent)
                    if kind in {"table", "view"}:
                        self.tables.add(parent)
            frontier = following - self.parents.keys()

    def accountable_products(self, asset_id: int) -> set[int]:
        # Keep each Asset's ancestry separate even when several share a batch or ancestor.
        pending, visited, products = {asset_id}, set(), set()
        while pending:
            identity = pending.pop()
            visited.add(identity)
            products.update(self._direct.get(identity, ()))
            pending.update(self.parents[identity] - visited)
        return products

    def belongs(self, asset_id: int, product_id: int) -> bool:
        # Family reuse never grants a Product access without an actual mapping.
        assigned = self.accountable_products(asset_id)
        return (
            product_id in assigned and len({self._families[p] for p in assigned}) == 1
        )

    def table_belongs(
        self, table_id: int, product_id: int, column_ids: set[int]
    ) -> bool:
        # Only an unassigned table can derive its scope solely from mapped columns.
        if self.accountable_products(table_id):
            return self.belongs(table_id, product_id)
        return bool(column_ids) and all(
            self.belongs(column_id, product_id) for column_id in column_ids
        )
