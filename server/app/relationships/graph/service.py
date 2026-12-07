"""Read-only glossary models and term-centered relationship neighborhoods.

The traversal is a pure function of (root, depth, direction, type filter, data):
a level-by-level breadth-first search that orders each level's new assertions by
relationship id. A page is a contiguous window of that sequence, so a cursor is
just an offset guarded by a fingerprint of the traversal parameters. Glossary
models use keyset pagination across owned nodes, then incident assertions.
"""

import base64
import binascii
import hashlib
import json
from collections.abc import Collection

from fastapi import HTTPException
from sqlalchemy.orm import Session

import app.business_terms.service as term_service
from app.glossaries import service as glossary_service
from app.relationships.graph import repository
from app.relationships.graph.repository import EdgeRow, NodeRow
from app.relationships.graph.schemas import (
    GlossaryGraphResponse,
    GraphEdge,
    GraphLimits,
    GraphNode,
    GraphTruncation,
    TermGraphResponse,
)
from app.users.model import User

MAX_DEPTH = 3
MAX_NODE_LIMIT = 500
MAX_EDGE_LIMIT = 1000
MAX_TYPE_FILTERS = 50
DEFAULT_NODE_LIMIT = 100
DEFAULT_EDGE_LIMIT = 200
MIN_NODE_LIMIT = 3  # a root plus both endpoints of one edge, so every page progresses
QUERY_BATCH_SIZE = 500
PREVIEW_LENGTH = 200


def _fingerprint(root: int, depth: int, direction: str, type_ids: list[int]) -> str:
    raw = json.dumps([root, depth, direction, type_ids])
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _encode_cursor(offset: int, fingerprint: str) -> str:
    raw = json.dumps({"o": offset, "f": fingerprint}).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(cursor: str, fingerprint: str) -> int:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
        offset, found = int(payload["o"]), payload["f"]
    except (binascii.Error, ValueError, KeyError, TypeError):
        raise HTTPException(status_code=422, detail="Invalid cursor") from None
    if found != fingerprint or offset < 0:
        raise HTTPException(
            status_code=422, detail="Cursor does not match the graph request"
        )
    return offset


def _preview(definition: str) -> str:
    text = " ".join((definition or "").split())
    if len(text) <= PREVIEW_LENGTH:
        return text
    return text[: PREVIEW_LENGTH - 1].rstrip() + "…"


def _traverse(
    db: Session,
    root_id: int,
    depth: int,
    direction: str,
    type_ids: list[int],
    user: User | None,
) -> tuple[list[EdgeRow], dict[int, int]]:
    """Shortest-hop BFS, followed by all assertions within the reached node set."""
    node_depth = {root_id: 0}
    sequence: list[EdgeRow] = []
    seen_edges: set[int] = set()
    frontier = [root_id]
    for level in range(1, depth + 1):
        if not frontier:
            break
        rows_by_id = {}
        for start in range(0, len(frontier), QUERY_BATCH_SIZE):
            for row in repository.visible_edges(
                db,
                frontier[start : start + QUERY_BATCH_SIZE],
                direction,
                type_ids,
                user,
            ):
                rows_by_id[row.id] = row
        rows = sorted(rows_by_id.values(), key=lambda row: row.id)
        discovered: list[int] = []
        for row in rows:
            if row.id in seen_edges:
                continue
            seen_edges.add(row.id)
            sequence.append(row)
            for endpoint in (row.subject_id, row.object_id):
                if endpoint not in node_depth:
                    node_depth[endpoint] = level
                    discovered.append(endpoint)
        frontier = sorted(discovered)
    # Boundary-to-boundary assertions belong to the induced neighborhood, but
    # a boundary's fourth-hop endpoint does not. Count persisted assertions only.
    ids = sorted(node_depth)
    for start in range(0, len(ids), QUERY_BATCH_SIZE):
        for row in repository.visible_edges(
            db, ids[start : start + QUERY_BATCH_SIZE], "both", type_ids, user
        ):
            if direction != "both" and _direction_for(row, root_id) not in (
                direction,
                "indirect",
            ):
                continue
            if (
                row.id not in seen_edges
                and row.subject_id in node_depth
                and row.object_id in node_depth
            ):
                seen_edges.add(row.id)
                sequence.append(row)
    return sequence, node_depth


def _direction_for(row: EdgeRow, root_id: int) -> str:
    if row.subject_id == root_id:
        return "outgoing"
    if row.object_id == root_id:
        return "incoming"
    return "indirect"


def _page_incidence(rows: Collection[EdgeRow], direction: str) -> dict[int, int]:
    """Mirror of repository.count_incident over the emitted edges."""
    counts: dict[int, int] = {}
    outgoing = direction in ("outgoing", "both")
    incoming = direction in ("incoming", "both")
    for row in rows:
        if outgoing:
            counts[row.subject_id] = counts.get(row.subject_id, 0) + 1
        if incoming and not (outgoing and row.subject_id == row.object_id):
            counts[row.object_id] = counts.get(row.object_id, 0) + 1
    return counts


def get_graph(
    db: Session,
    term_id: int,
    actor: User | None,
    *,
    depth: int,
    direction: str,
    relationship_type_ids: list[int],
    node_limit: int,
    edge_limit: int,
    cursor: str | None,
) -> TermGraphResponse:
    if actor is None:
        from app.business_terms.models.term import BusinessTerm
        from app.discovery.visibility import PublicVisibility

        PublicVisibility().require(db, "business_term", term_id)
        root = db.get(BusinessTerm, term_id)
        assert root is not None
    else:
        root = term_service.readable_term(db, term_id, actor)
    if root.archived or root.published_revision_id is None:
        raise HTTPException(status_code=404, detail="Business term not found")

    type_ids = sorted(set(relationship_type_ids))
    fingerprint = _fingerprint(root.id, depth, direction, type_ids)
    skip = _decode_cursor(cursor, fingerprint) if cursor else 0
    sequence, node_depth = _traverse(db, root.id, depth, direction, type_ids, actor)
    if skip > len(sequence):
        raise HTTPException(status_code=422, detail="Cursor is beyond the graph")
    window = sequence[skip:]

    emitted: list[EdgeRow] = []
    page_nodes = {root.id}
    reason: str | None = None
    for row in window:
        if len(emitted) >= edge_limit:
            reason = "edge_limit"
            break
        needed = page_nodes | {row.subject_id, row.object_id}
        if len(needed) > node_limit:
            reason = "node_limit"
            break
        page_nodes = needed
        emitted.append(row)

    details = repository.load_nodes(db, page_nodes, actor)
    if root.id not in details:
        raise HTTPException(status_code=404, detail="Business term not found")
    if page_nodes != set(details):
        raise HTTPException(
            status_code=409, detail="Graph changed while loading. Retry."
        )
    page_nodes = {root.id} | {
        endpoint for row in emitted for endpoint in (row.subject_id, row.object_id)
    }

    totals = repository.count_incident(db, page_nodes, direction, type_ids, actor)
    in_page = _page_incidence(emitted, direction)

    def node(detail: NodeRow) -> GraphNode:
        return GraphNode(
            id=detail.id,
            name=detail.name,
            kind=detail.kind,
            definition_preview=_preview(detail.definition),
            glossary_id=detail.glossary_id,
            glossary_name=detail.glossary_name,
            published_revision_id=detail.published_revision_id,
            is_root=detail.id == root.id,
            distance_from_root=node_depth.get(detail.id, 0),
            more_neighbors=max(0, totals.get(detail.id, 0) - in_page.get(detail.id, 0)),
        )

    nodes = sorted(
        (node(details[i]) for i in page_nodes),
        key=lambda n: (n.distance_from_root, n.id),
    )
    edges = [
        GraphEdge(
            id=row.id,
            source_term_id=row.subject_id,
            target_term_id=row.object_id,
            relationship_type_id=row.type_id,
            type_key=row.type_key,
            type_label=row.type_label,
            type_inverse_label=row.type_inverse_label,
            owning_glossary_id=row.owning_glossary_id,
            is_critical=row.is_critical,
            direction=_direction_for(row, root.id),  # type: ignore[arg-type]
        )
        for row in emitted
    ]

    more = len(window) > len(emitted)
    next_cursor = _encode_cursor(skip + len(emitted), fingerprint) if more else None
    return TermGraphResponse(
        root_id=root.id,
        nodes=nodes,
        edges=edges,
        limits=GraphLimits(
            depth=depth,
            node_limit=node_limit,
            edge_limit=edge_limit,
            direction=direction,  # type: ignore[arg-type]
            relationship_type_ids=type_ids,
        ),
        truncation=GraphTruncation(
            truncated=more,
            reasons=[reason] if more and reason else [],  # type: ignore[list-item]
            next_cursor=next_cursor,
        ),
    )


def get_glossary_graph(
    db: Session,
    glossary_id: int,
    actor: User | None,
    *,
    page_size: int,
    cursor: str | None,
) -> GlossaryGraphResponse:
    if actor is None:
        from app.discovery.visibility import PublicVisibility

        PublicVisibility().require(db, "glossary", glossary_id)
    else:
        glossary_service.get_readable_glossary(db, glossary_id, actor)
    fingerprint = _fingerprint(glossary_id, 0, "glossary_model", [])
    # Cursor parity encodes the phase: owned nodes first, then incident assertions.
    position = _decode_cursor(cursor, fingerprint) if cursor else 0
    edge_phase = position % 2 == 1
    after_id = position // 2
    rows: list[EdgeRow] = []
    next_position: int | None = None
    if not edge_phase:
        ids = repository.glossary_node_page(
            db, glossary_id, actor, after_id, page_size + 1
        )
        more = len(ids) > page_size
        ids = ids[:page_size]
        next_position = ids[-1] * 2 if more else 1
    else:
        rows = repository.glossary_edge_page(
            db, glossary_id, actor, after_id, page_size + 1
        )
        more = len(rows) > page_size
        rows = rows[:page_size]
        ids = sorted(
            {endpoint for row in rows for endpoint in (row.subject_id, row.object_id)}
        )
        if more:
            next_position = rows[-1].id * 2 + 1
    details = {}
    for start in range(0, len(ids), QUERY_BATCH_SIZE):
        details.update(
            repository.load_nodes(db, ids[start : start + QUERY_BATCH_SIZE], actor)
        )
    if set(ids) != set(details):
        raise HTTPException(
            status_code=409, detail="Graph changed while loading. Retry."
        )
    total_nodes, total_edges = repository.glossary_counts(db, glossary_id, actor)
    return GlossaryGraphResponse(
        glossary_id=glossary_id,
        nodes=[
            GraphNode(
                id=detail.id,
                name=detail.name,
                kind=detail.kind,
                definition_preview=_preview(detail.definition),
                glossary_id=detail.glossary_id,
                glossary_name=detail.glossary_name,
                published_revision_id=detail.published_revision_id,
                distance_from_root=None,
                is_root=False,
                belongs_to_selected_glossary=detail.glossary_id == glossary_id,
                is_external_context=detail.glossary_id != glossary_id,
                more_neighbors=0,
            )
            for detail in sorted(details.values(), key=lambda node: node.id)
        ],
        edges=[
            GraphEdge(
                id=row.id,
                source_term_id=row.subject_id,
                target_term_id=row.object_id,
                relationship_type_id=row.type_id,
                type_key=row.type_key,
                type_label=row.type_label,
                type_inverse_label=row.type_inverse_label,
                owning_glossary_id=row.owning_glossary_id,
                is_critical=row.is_critical,
                direction="outgoing"
                if details[row.subject_id].glossary_id == glossary_id
                else "incoming",
            )
            for row in rows
        ],
        total_nodes=total_nodes,
        total_edges=total_edges,
        page_size=page_size,
        truncation=GraphTruncation(
            truncated=next_position is not None,
            reasons=["node_limit" if not edge_phase else "edge_limit"]
            if next_position is not None
            else [],
            next_cursor=_encode_cursor(next_position, fingerprint)
            if next_position is not None
            else None,
        ),
    )
