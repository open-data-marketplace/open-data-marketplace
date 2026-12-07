"""Transaction-local preloads avoid repeating invariant source import lookups."""

from collections import defaultdict
from typing import TYPE_CHECKING

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, attributes, selectinload

from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.connectors.errors import ConnectorDiscoveryError
from app.connectors.models import DiscoveryBatch

if TYPE_CHECKING:
    from app.source_systems.scan_model import DiscoveredContainer

MAX_KEYS = 4000
MAX_ROWS = 12000


class SourceBatch:
    """Only one bounded Unity batch can use these maps; sessions never share them."""

    def __init__(
        self,
        db: Session,
        source_id: int,
        batch: DiscoveryBatch,
        *,
        matched_ids: set[int] | None = None,
        snapshots: dict[int, Asset] | None = None,
    ) -> None:
        # Every physical locator includes its original case and source-local namespace.
        self.source_id = source_id
        # Container references are valid only within this fenced application transaction.
        self.container_lookups: dict[
            tuple[bool, int | str], DiscoveredContainer | None
        ] = {}
        self.strict = matched_ids is not None
        self.types = {
            row.code: row
            for row in db.scalars(
                select(AssetType)
                .where(
                    AssetType.code.in_({item.asset_type_code for item in batch.assets})
                )
                .with_for_update(read=True)
            )
        }
        self.definitions: dict[int, list[AssetAttributeType]] = defaultdict(list)
        definitions = list(
            db.scalars(
                select(AssetAttributeType)
                .where(
                    AssetAttributeType.asset_type_id.in_(
                        [row.id for row in self.types.values()]
                    ),
                    AssetAttributeType.is_active.is_(True),
                )
                .order_by(
                    AssetAttributeType.sort_order,
                    AssetAttributeType.name,
                    AssetAttributeType.id,
                )
                .limit(MAX_ROWS + 1)
                .with_for_update(read=True)
            )
        )
        if self.strict and len(definitions) > MAX_ROWS:
            raise ConnectorDiscoveryError()
        if len(definitions) <= MAX_ROWS:
            for row in self.types.values():
                self.definitions[row.id] = []
            for definition in definitions:
                self.definitions[definition.asset_type_id].append(definition)
        names = {
            name
            for item in batch.assets
            for name in (
                item.external_qualified_name,
                item.parent_external_qualified_name,
            )
            if name is not None
        }
        names.update(
            name
            for edge in batch.relationships
            for name in (
                edge.source_external_qualified_name,
                edge.target_external_qualified_name,
            )
        )
        tokens = {
            item.external_id for item in batch.assets if item.external_id is not None
        }
        self.by_id: dict[int, Asset] = {}
        self.identities: dict[str, Asset | None] = {}
        self.locators: dict[str, list[Asset]] = {}
        self.previous_names: dict[int, str | None] = {}
        self.previous_tokens: dict[int, str | None] = {}
        self.values: dict[int, list[AssetAttributeValue]] = {}
        self.value_rows = 0
        self.values_enabled = True
        self.edges: dict[tuple[int, int, int], AssetRelationship] = {}
        self.incoming: dict[int, list[AssetRelationship]] = defaultdict(list)
        self.relationship_types: dict[str, AssetRelationshipType] = {}
        self.edge_targets: set[int] = set()
        if len(names) + len(tokens) > MAX_KEYS:
            if self.strict:
                raise ConnectorDiscoveryError()
            return
        rows = list(
            db.scalars(
                select(Asset)
                .where(
                    Asset.source_system_id == source_id,
                    Asset.id.not_in(snapshots or ()),
                    or_(
                        Asset.id.in_(matched_ids or ()),
                        Asset.external_id.in_(tokens),
                        Asset.external_qualified_name.collate("C").in_(names),
                    ),
                )
                .options(selectinload(Asset.asset_type))
                .order_by(Asset.id)
                .with_for_update(of=Asset)
                .limit(MAX_ROWS + 1)
                .execution_options(include_excluded_assets=True)
            )
        )
        if len(rows) > MAX_ROWS:
            if self.strict:
                raise ConnectorDiscoveryError()
            return
        # Installation collations can equate non-identical tokens; cache exact positive matches only.
        self.identities = {}
        self.locators = {name: [] for name in names}
        for row in rows:
            self.remember(row)
        # Locked scalar snapshots provide unchanged endpoints without attaching every observed Asset to the ORM.
        for row in (snapshots or {}).values():
            attributes.set_committed_value(
                row,
                "asset_type",
                next(t for t in self.types.values() if t.id == row.asset_type_id),
            )
            self.remember(row)
        ids = list(self.by_id)
        values = list(
            db.scalars(
                select(AssetAttributeValue)
                .where(AssetAttributeValue.asset_id.in_(ids))
                .order_by(
                    AssetAttributeValue.attribute_type_id, AssetAttributeValue.position
                )
                .limit(MAX_ROWS + 1)
                .with_for_update()
            )
        )
        if self.strict and len(values) > MAX_ROWS:
            raise ConnectorDiscoveryError()
        if len(values) <= MAX_ROWS:
            self.values = {identifier: [] for identifier in ids}
            for value in values:
                self.values[value.asset_id].append(value)
            self.value_rows = len(values)
        else:
            self.values_enabled = False
        relationship_codes = {
            edge.relationship_type_code for edge in batch.relationships
        } | {
            item.parent_relationship_type_code
            for item in batch.assets
            if item.parent_external_qualified_name is not None
        }
        self.relationship_types = {
            row.code: row
            for row in db.scalars(
                select(AssetRelationshipType)
                .where(
                    AssetRelationshipType.code.in_(relationship_codes),
                    AssetRelationshipType.is_active.is_(True),
                )
                .options(selectinload(AssetRelationshipType.constraints))
                .with_for_update(read=True)
            )
        }
        edges = list(
            db.scalars(
                select(AssetRelationship)
                .where(AssetRelationship.target_asset_id.in_(ids))
                .order_by(AssetRelationship.id)
                .with_for_update()
                .limit(MAX_ROWS + 1)
            )
        )
        if self.strict and len(edges) > MAX_ROWS:
            raise ConnectorDiscoveryError()
        if len(edges) <= MAX_ROWS:
            self.edge_targets = set(ids)
            self.incoming = defaultdict(list, {identifier: [] for identifier in ids})
            for edge in edges:
                self.remember_edge(edge)

    def remember(self, asset: Asset) -> None:
        # Provider moves invalidate the old locator immediately inside this transaction.
        if len(self.previous_names) >= MAX_ROWS and asset.id not in self.previous_names:
            # Overflow invalidates this key rather than pretending a newly created parent is absent.
            if asset.external_qualified_name is not None:
                self.locators.pop(asset.external_qualified_name, None)
            if asset.external_id is not None:
                self.identities.pop(asset.external_id, None)
            return
        self.by_id[asset.id] = asset
        previous = self.previous_names.get(asset.id)
        if (
            previous is not None
            and previous != asset.external_qualified_name
            and previous in self.locators
        ):
            self.locators[previous] = [
                row for row in self.locators[previous] if row.id != asset.id
            ]
        old_token = self.previous_tokens.get(asset.id)
        if old_token is not None and old_token != asset.external_id:
            self.identities.pop(old_token, None)
        if asset.external_id is not None and (
            asset.external_id in self.identities or len(self.identities) < MAX_KEYS
        ):
            self.identities[asset.external_id] = asset
        name = asset.external_qualified_name
        if name is not None and (
            name in self.locators or len(self.locators) < MAX_KEYS
        ):
            located = self.locators.setdefault(name, [])
            if all(row.id != asset.id for row in located):
                located.append(asset)
        self.previous_names[asset.id] = name
        self.previous_tokens[asset.id] = asset.external_id

    def remember_edge(self, edge: AssetRelationship) -> None:
        # New containment becomes available to later references without a second SELECT.
        if len(self.edges) >= MAX_ROWS:
            self.edge_targets.discard(edge.target_asset_id)
            return
        if len(self.edges) < MAX_ROWS:
            self.edges[
                (edge.relationship_type_id, edge.source_asset_id, edge.target_asset_id)
            ] = edge
            self.incoming[edge.target_asset_id].append(edge)

    def remember_created(self, asset: Asset) -> None:
        # Newly committed identities have no earlier attribute values or incoming relationships.
        self.replace_values(asset.id, [])
        if len(self.edge_targets) < MAX_ROWS:
            self.edge_targets.add(asset.id)

    def replace_values(self, asset_id: int, values: list[AssetAttributeValue]) -> None:
        # Overflow falls back to validated per-Asset queries rather than retaining an incomplete value population.
        if not self.values_enabled:
            return
        count = self.value_rows - len(self.values.get(asset_id, [])) + len(values)
        if (
            count > MAX_ROWS
            or len(self.values) >= MAX_ROWS
            and asset_id not in self.values
        ):
            self.values.clear()
            self.value_rows = 0
            self.values_enabled = False
            return
        self.values[asset_id] = values
        self.value_rows = count


def current_batch(db: Session, source_id: int | None = None) -> SourceBatch | None:
    # Ordinary connectors and request sessions retain their original lookup path.
    value = db.info.get("source_import_batch")
    return (
        value
        if isinstance(value, SourceBatch)
        and (source_id is None or value.source_id == source_id)
        else None
    )


def identity_lookup(
    db: Session, source_id: int, token: str
) -> tuple[bool, Asset | None]:
    # An absent preloaded identity differs from a key outside the bounded preload.
    batch = current_batch(db, source_id)
    return (
        (True, batch.identities[token])
        if batch is not None and token in batch.identities
        else (False, None)
    )


def locator_lookup(db: Session, source_id: int, name: str) -> tuple[bool, list[Asset]]:
    # All retained generations at a locator remain visible to the original identity validation rules.
    batch = current_batch(db, source_id)
    return (
        (True, batch.locators[name])
        if batch is not None and name in batch.locators
        else (False, [])
    )
