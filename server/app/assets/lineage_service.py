"""Read bounded technical lineage graphs from explicit Data Flow relationships."""

import re
from collections import deque
from contextlib import closing
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Literal
from urllib.parse import unquote

from fastapi import HTTPException
from pydantic import JsonValue, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased, joinedload

from app.assets.default_metamodel import CONTAINS_CODE, DATA_FLOW_CODE
from app.assets.lineage_schemas import (
    LineageAssetContext,
    LineageEdge,
    LineageGraphResponse,
    LineageLevel,
    LineageNode,
    LineageNodeDirection,
    LineageProvider,
    LineageRootAsset,
    LineageTraversalDirection,
)
from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.assets.schemas import AssetTypeSummary
from app.connectors.errors import ConnectorError
from app.core.config import EncryptionConfigurationError
from app.core.credentials import CredentialDecryptionError, decrypt_password
from app.source_systems.model import SourceSystemConnection
from app.source_systems.schemas import SourceSystemSummary
from app.unity_catalog.configuration import (
    UnityCatalogConnectionOptions,
    databricks_host,
)
from app.unity_catalog.connector.client import (
    UnityCatalogRestClient,
)
from app.unity_catalog.connector.mapping import qualified_name

MAX_LINEAGE_DEPTH = 5
MAX_LINEAGE_NODES = 500
MAX_LINEAGE_EDGES = 1000
_HIERARCHY_DEPTH = 3
TraversalSide = Literal["upstream", "downstream"]
_TRAVERSAL_DIRECTIONS: tuple[TraversalSide, TraversalSide] = (
    "upstream",
    "downstream",
)


@dataclass
class _NodeState:
    asset: Asset | None
    distance: int
    directions: set[Literal["upstream", "downstream"]] = field(default_factory=set)


@dataclass
class _LiveEdge:
    source_asset_id: int
    target_asset_id: int
    metadata: dict[str, JsonValue] | None = None


def read_lineage(
    asset_id: int,
    db: Session,
    *,
    direction: LineageTraversalDirection,
    depth: int,
    level: LineageLevel,
    provider: LineageProvider = "persisted",
) -> LineageGraphResponse:
    """All signed-in readers can inspect bounded lineage; editing Assets requires separate authority."""
    if not 1 <= depth <= MAX_LINEAGE_DEPTH:
        raise HTTPException(
            status_code=422,
            detail=f"Lineage depth must be between 1 and {MAX_LINEAGE_DEPTH}",
        )

    root = db.scalar(
        select(Asset)
        .options(joinedload(Asset.asset_type), joinedload(Asset.source_system))
        .where(Asset.id == asset_id)
    )
    if root is None:
        raise HTTPException(status_code=404, detail="Asset not found")

    if root.asset_type.code not in {"table", "view", "column", "collection"}:
        raise HTTPException(
            status_code=422,
            detail="Lineage is supported only for table, view, collection and column Assets",
        )
    if root.asset_type.code == "column" and level == "table":
        raise HTTPException(
            status_code=422,
            detail="Column Assets support only column-level lineage",
        )

    asset_type_ids = _required_asset_type_ids(db)
    relationship_type_ids = _required_relationship_type_ids(db)
    graph_asset_type_id = asset_type_ids[level]
    graph_asset_type_ids = (
        [
            asset_type_ids[code]
            for code in ("table", "view", "collection")
            if code in asset_type_ids
        ]
        if level == "table"
        else [graph_asset_type_id]
    )
    contains_type_id = relationship_type_ids[CONTAINS_CODE]
    data_flow_type_id = relationship_type_ids[DATA_FLOW_CODE]

    if provider == "databricks":
        live = _read_databricks_lineage(
            db,
            root=root,
            direction=direction,
            depth=depth,
            level=level,
            relationship_type_ids=relationship_type_ids,
            graph_asset_type_ids=graph_asset_type_ids,
        )
        if live is not None:
            return live

    if root.asset_type.code == "collection" and level == "column":
        raise HTTPException(
            422, "Collection lineage is available at dataset level only"
        )
    if root.asset_type.code in {"table", "view"} and level == "column":
        root_ids, truncated = _table_column_roots(
            db,
            root.id,
            asset_type_ids["column"],
            contains_type_id,
        )
    else:
        root_ids, truncated = [root.id], False

    assets_by_id = _load_assets(db, root_ids)
    if len(assets_by_id) != len(root_ids):
        raise RuntimeError("A lineage root Asset disappeared during graph loading")

    nodes = {
        root_id: _NodeState(asset=assets_by_id[root_id], distance=0)
        for root_id in root_ids
    }
    edges: dict[int, AssetRelationship] = {}
    traversal_directions: tuple[TraversalSide, ...] = (
        _TRAVERSAL_DIRECTIONS if direction == "both" else (direction,)
    )
    visited = {side: set(root_ids) for side in traversal_directions}
    frontiers = {side: list(root_ids) for side in traversal_directions}
    stopped_at_limit = False

    for hop in range(1, depth + 1):
        next_frontiers = {side: [] for side in traversal_directions}
        queued_next = {side: set() for side in traversal_directions}
        pending_assets: set[int] = set()

        for side in traversal_directions:
            frontier = frontiers[side]
            if not frontier:
                continue

            relationships = _read_frontier_relationships(
                db,
                frontier,
                relationship_type_id=data_flow_type_id,
                asset_type_ids=graph_asset_type_ids,
                direction=side,
            )
            has_more_relationships = len(relationships) > MAX_LINEAGE_EDGES
            for relationship in relationships[: MAX_LINEAGE_EDGES + 1]:
                if relationship.id not in edges and len(edges) >= MAX_LINEAGE_EDGES:
                    truncated = True
                    stopped_at_limit = True
                    break

                adjacent_id = (
                    relationship.source_asset_id
                    if side == "upstream"
                    else relationship.target_asset_id
                )
                if adjacent_id not in nodes:
                    if len(nodes) >= MAX_LINEAGE_NODES:
                        truncated = True
                        stopped_at_limit = True
                        break
                    nodes[adjacent_id] = _NodeState(asset=None, distance=hop)
                    pending_assets.add(adjacent_id)
                state = nodes[adjacent_id]
                state.distance = min(state.distance, hop)
                if adjacent_id not in root_ids:
                    state.directions.add(side)
                edges[relationship.id] = relationship

                if adjacent_id not in visited[side]:
                    visited[side].add(adjacent_id)
                    if adjacent_id not in queued_next[side]:
                        next_frontiers[side].append(adjacent_id)
                        queued_next[side].add(adjacent_id)

            if has_more_relationships:
                truncated = True
                stopped_at_limit = True
            if stopped_at_limit:
                break

        if pending_assets:
            loaded_assets = _load_assets(db, sorted(pending_assets))
            if set(loaded_assets) != pending_assets:
                raise RuntimeError("A lineage Asset disappeared during graph loading")
            for asset_id_, asset in loaded_assets.items():
                nodes[asset_id_].asset = asset

        if stopped_at_limit:
            break
        frontiers = next_frontiers

    if any(state.asset is None for state in nodes.values()):
        raise RuntimeError("A lineage Asset was not loaded before graph serialization")
    assets = {
        node_id: state.asset
        for node_id, state in nodes.items()
        if state.asset is not None
    }
    contexts = _resolve_hierarchy_contexts(db, assets, contains_type_id)

    response_nodes = [
        _serialize_node(node_id, nodes[node_id], contexts[node_id])
        for node_id in sorted(nodes)
    ]
    # Only evidence for already-visible edges is exposed; provider payloads and denied names stay private.
    from app.source_systems.lineage_model import SourceLineageObservation

    providers: dict[int, set[str]] = {}
    if edges:
        for edge_id, provider_code in db.execute(
            select(
                SourceLineageObservation.relationship_id,
                SourceLineageObservation.provider,
            ).where(SourceLineageObservation.relationship_id.in_(edges))
        ):
            label = (
                "Imported test lineage"
                if provider_code.startswith("fixture_file:")
                else "Unity Catalog declared dependencies"
                if provider_code == "unity_catalog_dependencies"
                else "Databricks SQL table lineage"
                if provider_code == "databricks_sql_table_lineage"
                else "Databricks SQL column lineage"
                if provider_code == "databricks_sql_column_lineage"
                else "Imported source lineage"
            )
            providers.setdefault(edge_id, set()).add(label)
    response_edges = [
        LineageEdge(
            id=relationship.id,
            source_asset_id=relationship.source_asset_id,
            target_asset_id=relationship.target_asset_id,
            metadata=(
                {
                    **(relationship.metadata_json or {}),
                    "lineage_provider": ", ".join(sorted(providers[relationship.id])),
                    "lineage_scope": "Both endpoints included in source scan scope",
                }
                if relationship.id in providers
                else relationship.metadata_json
            ),
        )
        for relationship in sorted(edges.values(), key=lambda edge: edge.id)
    ]
    return LineageGraphResponse(
        root_asset_id=root.id,
        root_asset_type=root.asset_type.code,
        root_asset=_serialize_root(root),
        level=level,
        direction=direction,
        depth=depth,
        nodes=response_nodes,
        edges=response_edges,
        truncated=truncated,
    )


_TABLE_PART = r"(?:`(?:[^`]|``)+`|[^.`\s]+)"
_TABLE_IDENTIFIER = re.compile(rf"({_TABLE_PART})\.({_TABLE_PART})\.({_TABLE_PART})")


def _read_databricks_lineage(
    db: Session,
    *,
    root: Asset,
    direction: LineageTraversalDirection,
    depth: int,
    level: LineageLevel,
    relationship_type_ids: dict[str, int],
    graph_asset_type_ids: list[int],
) -> LineageGraphResponse | None:
    # Live requests are table/view only; column lineage keeps using persisted graph evidence.
    if (
        level != "table"
        or root.asset_type.code not in {"table", "view"}
        or root.source_system is None
        or root.source_system_id is None
        or root.source_system.source_type != "unity_catalog"
    ):
        return None

    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == root.source_system_id,
            SourceSystemConnection.connector_type == "unity_catalog",
            SourceSystemConnection.is_enabled.is_(True),
        )
    )
    if connection is None or not connection.encrypted_password:
        return None

    try:
        options = UnityCatalogConnectionOptions.model_validate(
            connection.connection_options_json or {}
        )
    except ValidationError:
        return None
    if (
        options.protocol != "https"
        or options.authentication != "bearer"
        or not databricks_host(connection.host)
    ):
        return None
    try:
        token = decrypt_password(connection.encrypted_password).get_secret_value()
    except (EncryptionConfigurationError, CredentialDecryptionError):
        return None
    if not token:
        return None

    contains_type_id = relationship_type_ids[CONTAINS_CODE]
    source_code = root.source_system.code
    root_parts = _table_parts_from_asset_qualified_name(
        root.external_qualified_name, source_code
    )
    if root_parts is None:
        return None

    nodes: dict[int, _NodeState] = {root.id: _NodeState(asset=root, distance=0)}
    edges: dict[tuple[int, int], _LiveEdge] = {}
    truncated = False
    traversal_directions: tuple[TraversalSide, ...] = (
        _TRAVERSAL_DIRECTIONS if direction == "both" else (direction,)
    )
    visited = {side: {root.id} for side in traversal_directions}
    frontiers = {side: [root.id] for side in traversal_directions}
    edge_cache: dict[int, tuple[list[int], list[int]]] = {}

    with closing(
        UnityCatalogRestClient(
            connection.host,
            connection.port,
            token,
            timeout_seconds=30,
            protocol=options.protocol,
            authentication=options.authentication,
        )
    ) as client:
        for hop in range(1, depth + 1):
            next_frontiers = {side: [] for side in traversal_directions}
            queued_next = {side: set() for side in traversal_directions}
            stop = False
            for side in traversal_directions:
                for anchor_id in frontiers[side]:
                    neighbours = edge_cache.get(anchor_id)
                    if neighbours is None:
                        neighbours = _live_table_neighbors(
                            db,
                            client=client,
                            asset_id=anchor_id,
                            source_system_id=root.source_system_id,
                            source_code=source_code,
                            graph_asset_type_ids=graph_asset_type_ids,
                        )
                        if neighbours is None:
                            return None
                        edge_cache[anchor_id] = neighbours
                    upstream_ids, downstream_ids = neighbours
                    candidate_ids = (
                        upstream_ids if side == "upstream" else downstream_ids
                    )
                    for adjacent_id in candidate_ids:
                        if adjacent_id == anchor_id:
                            continue
                        if adjacent_id not in nodes:
                            if len(nodes) >= MAX_LINEAGE_NODES:
                                truncated = True
                                stop = True
                                break
                            adjacent_asset = _load_assets(db, [adjacent_id]).get(
                                adjacent_id
                            )
                            if adjacent_asset is None:
                                continue
                            nodes[adjacent_id] = _NodeState(
                                asset=adjacent_asset, distance=hop
                            )
                        state = nodes[adjacent_id]
                        state.distance = min(state.distance, hop)
                        state.directions.add(side)
                        source_id, target_id = (
                            (adjacent_id, anchor_id)
                            if side == "upstream"
                            else (anchor_id, adjacent_id)
                        )
                        key = (source_id, target_id)
                        if key not in edges:
                            if len(edges) >= MAX_LINEAGE_EDGES:
                                truncated = True
                                stop = True
                                break
                            edges[key] = _LiveEdge(
                                source_asset_id=source_id,
                                target_asset_id=target_id,
                                metadata={
                                    "lineage_provider": "Databricks Lineage API",
                                    "lineage_scope": "Fetched live from the Databricks workspace",
                                },
                            )
                        if adjacent_id not in visited[side]:
                            visited[side].add(adjacent_id)
                            if adjacent_id not in queued_next[side]:
                                next_frontiers[side].append(adjacent_id)
                                queued_next[side].add(adjacent_id)
                    if stop:
                        break
                if stop:
                    break
            if stop:
                break
            frontiers = next_frontiers
            if all(not frontiers[side] for side in traversal_directions):
                break

    contexts = _resolve_hierarchy_contexts(
        db,
        {node_id: state.asset for node_id, state in nodes.items() if state.asset},
        contains_type_id,
    )
    response_nodes = [
        _serialize_node(node_id, nodes[node_id], contexts[node_id])
        for node_id in sorted(nodes)
    ]
    response_edges = [
        LineageEdge(
            id=_live_edge_id(edge.source_asset_id, edge.target_asset_id),
            source_asset_id=edge.source_asset_id,
            target_asset_id=edge.target_asset_id,
            metadata=edge.metadata,
        )
        for edge in sorted(
            edges.values(),
            key=lambda item: (item.source_asset_id, item.target_asset_id),
        )
    ]
    return LineageGraphResponse(
        root_asset_id=root.id,
        root_asset_type=root.asset_type.code,
        root_asset=_serialize_root(root),
        level=level,
        direction=direction,
        depth=depth,
        nodes=response_nodes,
        edges=response_edges,
        truncated=truncated,
    )


def _live_table_neighbors(
    db: Session,
    *,
    client: UnityCatalogRestClient,
    asset_id: int,
    source_system_id: int,
    source_code: str,
    graph_asset_type_ids: list[int],
) -> tuple[list[int], list[int]] | None:
    asset = _load_assets(db, [asset_id]).get(asset_id)
    if asset is None:
        return [], []
    table_parts = _table_parts_from_asset_qualified_name(
        asset.external_qualified_name, source_code
    )
    if table_parts is None:
        return [], []
    try:
        payload = client.read_table_lineage(_table_identifier(table_parts))
    except ConnectorError:
        return None
    upstream_names = _lineage_table_identifiers(payload, "upstream")
    downstream_names = _lineage_table_identifiers(payload, "downstream")
    candidates = _resolve_lineage_assets(
        db,
        source_system_id=source_system_id,
        source_code=source_code,
        graph_asset_type_ids=graph_asset_type_ids,
        table_identifiers=upstream_names | downstream_names,
    )
    upstream_ids = sorted(
        {
            asset.id
            for identifier in upstream_names
            for asset in [candidates.get(identifier)]
            if asset is not None
        }
    )
    downstream_ids = sorted(
        {
            asset.id
            for identifier in downstream_names
            for asset in [candidates.get(identifier)]
            if asset is not None
        }
    )
    return upstream_ids, downstream_ids


def _lineage_table_identifiers(
    payload: dict[str, object], direction: TraversalSide
) -> set[str]:
    token = direction.lower()
    values: set[str] = set()
    for key, value in payload.items():
        if isinstance(value, list) and token in key.lower():
            for entry in value:
                table_parts = _table_parts_from_lineage_entry(entry)
                if table_parts is not None:
                    values.add(_table_identifier(table_parts))
        elif isinstance(value, dict):
            for nested_key, nested_value in value.items():
                if isinstance(nested_value, list) and token in nested_key.lower():
                    for entry in nested_value:
                        table_parts = _table_parts_from_lineage_entry(entry)
                        if table_parts is not None:
                            values.add(_table_identifier(table_parts))
    return values


def _table_parts_from_lineage_entry(
    value: object,
) -> tuple[str, str, str] | None:
    if isinstance(value, str):
        return _parse_table_identifier(value)
    if not isinstance(value, dict):
        return None

    parts = _table_parts_from_mapping(value)
    if parts is not None:
        return parts
    for nested_key, nested_value in value.items():
        if "table" not in nested_key.lower():
            continue
        if isinstance(nested_value, str):
            parts = _parse_table_identifier(nested_value)
            if parts is not None:
                return parts
        elif isinstance(nested_value, dict):
            parts = _table_parts_from_mapping(nested_value)
            if parts is not None:
                return parts
    return None


def _table_parts_from_mapping(
    value: dict[str, object],
) -> tuple[str, str, str] | None:
    for key in ("table_name", "full_name", "name"):
        raw = value.get(key)
        if isinstance(raw, str):
            parts = _parse_table_identifier(raw)
            if parts is not None:
                return parts
    catalog = next(
        (
            value.get(key)
            for key in ("catalog_name", "catalog", "catalogName")
            if isinstance(value.get(key), str) and value.get(key)
        ),
        None,
    )
    schema = next(
        (
            value.get(key)
            for key in ("schema_name", "schema", "schemaName")
            if isinstance(value.get(key), str) and value.get(key)
        ),
        None,
    )
    table = next(
        (
            value.get(key)
            for key in ("table_name", "table", "tableName", "name")
            if isinstance(value.get(key), str) and value.get(key)
        ),
        None,
    )
    if isinstance(catalog, str) and isinstance(schema, str) and isinstance(table, str):
        return catalog, schema, table
    return None


def _parse_table_identifier(value: str) -> tuple[str, str, str] | None:
    match = _TABLE_IDENTIFIER.fullmatch(value.strip())
    if match is None:
        return None
    parts = tuple(
        part[1:-1].replace("``", "`") if part.startswith("`") else part
        for part in match.groups()
    )
    return parts  # type: ignore[return-value]


def _table_identifier(parts: tuple[str, str, str]) -> str:
    return ".".join(
        "`" + part.replace("`", "``") + "`"
        if any(char in part for char in ".`") or any(char.isspace() for char in part)
        else part
        for part in parts
    )


def _table_parts_from_asset_qualified_name(
    value: str | None, source_code: str
) -> tuple[str, str, str] | None:
    if not isinstance(value, str) or not value.startswith("unity_catalog://"):
        return None
    parts = [
        unquote(segment) for segment in value[len("unity_catalog://") :].split("/")
    ]
    if len(parts) != 4 or parts[0] != source_code:
        return None
    return parts[1], parts[2], parts[3]


def _resolve_lineage_assets(
    db: Session,
    *,
    source_system_id: int,
    source_code: str,
    graph_asset_type_ids: list[int],
    table_identifiers: set[str],
) -> dict[str, Asset]:
    identifiers_to_names: dict[str, str] = {}
    for identifier in table_identifiers:
        parts = _parse_table_identifier(identifier)
        if parts is None:
            continue
        identifiers_to_names[identifier] = qualified_name(source_code, *parts)
    qualified_names = set(identifiers_to_names.values())
    if not qualified_names:
        return {}
    rows = db.scalars(
        select(Asset)
        .options(joinedload(Asset.asset_type), joinedload(Asset.source_system))
        .where(
            Asset.source_system_id == source_system_id,
            Asset.asset_type_id.in_(graph_asset_type_ids),
            Asset.scan_eligible.is_(True),
            Asset.external_qualified_name.in_(qualified_names),
        )
    ).all()
    by_name = {asset.external_qualified_name: asset for asset in rows}
    return {
        identifier: by_name[name]
        for identifier, name in identifiers_to_names.items()
        if name in by_name
    }


def _live_edge_id(source_asset_id: int, target_asset_id: int) -> int:
    # Deterministic synthetic IDs let the UI render non-persisted edges without database writes.
    return int(
        sha256(
            f"databricks-lineage:{source_asset_id}:{target_asset_id}".encode()
        ).hexdigest()[:15],
        16,
    )


def _required_asset_type_ids(db: Session) -> dict[str, int]:
    codes = {"table", "view", "column", "collection"}
    rows = db.execute(
        select(AssetType.code, AssetType.id).where(AssetType.code.in_(codes))
    ).all()
    ids = {code: asset_type_id for code, asset_type_id in rows}
    missing = {"table", "column"} - ids.keys()
    if missing:
        raise HTTPException(
            status_code=500,
            detail="Technical lineage asset types are not configured",
        )
    return ids


def _required_relationship_type_ids(db: Session) -> dict[str, int]:
    codes = {CONTAINS_CODE, DATA_FLOW_CODE}
    rows = db.execute(
        select(AssetRelationshipType.code, AssetRelationshipType.id).where(
            AssetRelationshipType.code.in_(codes)
        )
    ).all()
    ids = {code: relationship_type_id for code, relationship_type_id in rows}
    if codes - ids.keys():
        raise HTTPException(
            status_code=500,
            detail="Technical lineage relationship types are not configured",
        )
    return ids


def _table_column_roots(
    db: Session,
    table_id: int,
    column_type_id: int,
    contains_type_id: int,
) -> tuple[list[int], bool]:
    """Use explicit table containment as the root frontier for column lineage."""
    statement = (
        select(Asset.id)
        .join(
            AssetRelationship,
            AssetRelationship.target_asset_id == Asset.id,
        )
        .where(
            AssetRelationship.relationship_type_id == contains_type_id,
            AssetRelationship.source_asset_id == table_id,
            Asset.asset_type_id == column_type_id,
        )
        .order_by(Asset.id)
        .limit(MAX_LINEAGE_NODES + 1)
    )
    ids = list(db.scalars(statement))
    return ids[:MAX_LINEAGE_NODES], len(ids) > MAX_LINEAGE_NODES


def _read_frontier_relationships(
    db: Session,
    frontier: list[int],
    *,
    relationship_type_id: int,
    asset_type_ids: list[int],
    direction: Literal["upstream", "downstream"],
) -> list[AssetRelationship]:
    """Fetch one bounded traversal layer without querying once per Asset."""
    source_asset = aliased(Asset)
    target_asset = aliased(Asset)
    anchor = (
        AssetRelationship.target_asset_id
        if direction == "upstream"
        else AssetRelationship.source_asset_id
    )
    statement = (
        select(AssetRelationship)
        .join(source_asset, AssetRelationship.source_asset_id == source_asset.id)
        .join(target_asset, AssetRelationship.target_asset_id == target_asset.id)
        .where(
            AssetRelationship.relationship_type_id == relationship_type_id,
            anchor.in_(frontier),
            source_asset.asset_type_id.in_(asset_type_ids),
            target_asset.asset_type_id.in_(asset_type_ids),
            source_asset.scan_eligible.is_(True),
            target_asset.scan_eligible.is_(True),
        )
        .order_by(AssetRelationship.id)
        .limit(MAX_LINEAGE_EDGES + 1)
    )
    return list(db.scalars(statement))


def _load_assets(db: Session, asset_ids: list[int]) -> dict[int, Asset]:
    if not asset_ids:
        return {}
    statement = (
        select(Asset)
        .options(joinedload(Asset.asset_type), joinedload(Asset.source_system))
        .where(Asset.id.in_(asset_ids))
    )
    return {asset.id: asset for asset in db.scalars(statement).all()}


def _resolve_hierarchy_contexts(
    db: Session,
    assets: dict[int, Asset],
    contains_type_id: int,
    *,
    row_limit: int | None = None,
    extra_contexts: tuple[str, ...] = (),
) -> dict[int, dict[str, Asset | None]]:
    """Resolve up to three explicit containment hops in batches for all graph nodes."""
    parent_map: dict[int, list[Asset]] = {}
    seen_asset_ids = set(assets)
    frontier = set(assets)

    for _ in range(_HIERARCHY_DEPTH):
        if not frontier:
            break
        parent_asset = aliased(Asset)
        statement = (
            select(AssetRelationship.target_asset_id, parent_asset)
            .join(parent_asset, AssetRelationship.source_asset_id == parent_asset.id)
            .options(joinedload(parent_asset.asset_type))
            .where(
                AssetRelationship.relationship_type_id == contains_type_id,
                AssetRelationship.target_asset_id.in_(frontier),
            )
            .order_by(AssetRelationship.target_asset_id, AssetRelationship.id)
        )
        # Context must respect the caller's graph budget without becoming extra mapping nodes.
        if row_limit is not None:
            statement = statement.limit(row_limit + 1)
        rows = db.execute(statement).all()
        if row_limit is not None and len(rows) > row_limit:
            raise HTTPException(
                422, {"code": "graph_context_limit_exceeded", "limit": row_limit}
            )
        next_frontier: set[int] = set()
        for child_id, parent in rows:
            parent_map.setdefault(child_id, []).append(parent)
            if parent.id not in seen_asset_ids:
                seen_asset_ids.add(parent.id)
                next_frontier.add(parent.id)
        frontier = next_frontier

    result: dict[int, dict[str, Asset | None]] = {}
    for asset_id, asset in assets.items():
        candidates: dict[str, list[tuple[int, Asset]]] = {
            "catalog": [],
            "schema": [],
            "table": [],
            **{code: [] for code in extra_contexts},
        }
        queue = deque((parent, 1) for parent in parent_map.get(asset_id, []))
        visited = {asset_id}
        while queue:
            parent, distance = queue.popleft()
            if parent.id in visited or distance > _HIERARCHY_DEPTH:
                continue
            visited.add(parent.id)
            # A view is the table-level physical parent of its output columns, including column-root navigation.
            code = (
                "table" if parent.asset_type.code == "view" else parent.asset_type.code
            )
            if code in candidates and not (
                code == "table" and asset.asset_type.code in {"table", "view"}
            ):
                candidates[code].append((distance, parent))
            queue.extend(
                (ancestor, distance + 1)
                for ancestor in parent_map.get(parent.id, [])
                if distance < _HIERARCHY_DEPTH
            )
        result[asset_id] = {
            key: min(values, key=lambda item: (item[0], item[1].id))[1]
            if values
            else None
            for key, values in candidates.items()
        }
    return result


def _serialize_root(asset: Asset) -> LineageRootAsset:
    return LineageRootAsset(
        id=asset.id,
        name=asset.name,
        display_name=asset.display_name,
        asset_type=AssetTypeSummary.model_validate(asset.asset_type),
        external_qualified_name=asset.external_qualified_name,
    )


def _serialize_node(
    asset_id: int,
    state: _NodeState,
    contexts: dict[str, Asset | None],
) -> LineageNode:
    asset = state.asset
    if asset is None:
        raise RuntimeError("A lineage Asset was not loaded before serialization")
    if not state.directions:
        node_direction: LineageNodeDirection = "root"
    elif len(state.directions) == 2:
        node_direction = "both"
    else:
        node_direction = next(iter(state.directions))

    def context(code: str) -> LineageAssetContext | None:
        item = contexts[code]
        if item is None:
            return None
        return LineageAssetContext(
            id=item.id,
            name=item.name,
            display_name=item.display_name,
        )

    return LineageNode(
        id=asset.id,
        name=asset.name,
        display_name=asset.display_name,
        asset_type=AssetTypeSummary.model_validate(asset.asset_type),
        status=asset.status,
        source_system=(
            SourceSystemSummary.model_validate(asset.source_system)
            if asset.source_system
            else None
        ),
        external_qualified_name=asset.external_qualified_name,
        catalog=context("catalog"),
        schema_context=context("schema"),
        table=context("table"),
        distance=state.distance,
        direction=node_direction,
    )
