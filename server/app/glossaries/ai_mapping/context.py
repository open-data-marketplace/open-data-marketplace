"""Authoritative containment and explicitly allowlisted catalogue metadata."""

import json
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, defer, joinedload

from app.assets.access import require_asset_management
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
)
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contributions import (
    require_contribution,
    require_resource_contribution,
    term_asset_mapping_scope,
)
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.asset_mapping_service import require_mapping_domain
from app.business_terms.models.term import BusinessTerm
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_read_options
from app.glossaries.service import get_readable_glossary
from app.users.model import User


@dataclass
class MappingContext:
    """Only these allowlisted fields may cross the provider boundary."""

    glossary: dict[str, object]
    selected_asset: dict[str, object]
    terms: dict[int, dict[str, object]]
    assets: dict[int, dict[str, object]]
    existing: set[tuple[int, int]]


def checked_glossary(db: Session, glossary_id: int, actor: User) -> Glossary:
    # A mapper proposes writes, so its requester must have Glossary curation rights.
    glossary = get_readable_glossary(db, glossary_id, actor)
    if actor.is_disabled or not policy.can_manage_glossary(db, glossary, actor):
        raise HTTPException(403, "You cannot manage this Glossary")
    return glossary


def domain_context(db: Session, domain_id: int | None) -> list[dict[str, object]]:
    # Retain governing Domain ancestry without assuming names encode hierarchy.
    result: list[dict[str, object]] = []
    seen: set[int] = set()
    while domain_id is not None and domain_id not in seen:
        seen.add(domain_id)
        domain = db.get(Domain, domain_id)
        if domain is None:
            break
        result.append(
            {"id": domain.id, "name": domain.name, "description": domain.description}
        )
        domain_id = domain.parent_domain_id
    return result


def scope_assets(
    db: Session, selected_id: int, *, lock: bool = False
) -> tuple[Asset, dict[int, Asset]]:
    # Only explicit contains edges determine scope; arbitrary source metadata stays unread.
    selected = (
        db.scalar(
            select(Asset)
            .options(defer(Asset.metadata_json), joinedload(Asset.asset_type))
            .where(Asset.id == selected_id)
            .with_for_update(of=Asset)
            .execution_options(populate_existing=True)
        )
        if lock
        else db.get(Asset, selected_id, options=[defer(Asset.metadata_json)])
    )
    if selected is None or selected.status == "archived":
        raise HTTPException(404, "Eligible Data Asset not found")
    if selected.asset_type.code not in {"database", "table"}:
        raise HTTPException(422, "Select a database or table for AI mapping")
    nodes = {selected.id: selected}
    frontier = {selected.id}
    while frontier:
        statement = (
            select(Asset)
            .join(AssetRelationship, AssetRelationship.target_asset_id == Asset.id)
            .join(
                AssetRelationshipType,
                AssetRelationshipType.id == AssetRelationship.relationship_type_id,
            )
            .options(
                joinedload(Asset.asset_type),
                joinedload(Asset.source_system),
                defer(Asset.metadata_json),
            )
            .where(
                AssetRelationship.source_asset_id.in_(frontier),
                AssetRelationshipType.code == "contains",
            )
        )
        if lock:
            statement = statement.with_for_update(of=Asset).execution_options(
                populate_existing=True
            )
        children = list(db.scalars(statement).unique())
        frontier = set()
        for child in children:
            # A Table selection has only Column descendants as eligible scope.
            if (
                selected.asset_type.code == "table"
                and child.asset_type.code != "column"
            ):
                continue
            # Containers such as Views still lead to eligible descendant Columns.
            if child.id not in nodes:
                nodes[child.id] = child
                # Tables include columns, even when the starting selection is a database.
                if child.asset_type.code != "column":
                    frontier.add(child.id)
    return selected, nodes


def asset_context(db: Session, nodes: dict[int, Asset]) -> dict[int, dict[str, object]]:
    # Expand parents in bulk so every candidate carries its database/schema/table context.
    all_nodes = dict(nodes)
    parents: dict[int, set[int]] = {}
    frontier = set(nodes)
    while frontier:
        edges = list(
            db.execute(
                select(
                    AssetRelationship.source_asset_id, AssetRelationship.target_asset_id
                )
                .join(AssetRelationshipType)
                .where(
                    AssetRelationship.target_asset_id.in_(frontier),
                    AssetRelationshipType.code == "contains",
                )
            )
        )
        needed: set[int] = set()
        for parent, child in edges:
            parents.setdefault(child, set()).add(parent)
            if parent not in all_nodes:
                needed.add(parent)
        loaded = (
            list(
                db.scalars(
                    select(Asset)
                    .options(
                        joinedload(Asset.asset_type),
                        joinedload(Asset.source_system),
                        defer(Asset.metadata_json),
                    )
                    .where(Asset.id.in_(needed))
                ).unique()
            )
            if needed
            else []
        )
        all_nodes.update({a.id: a for a in loaded})
        frontier = {a.id for a in loaded}
    # Column types are catalogue attributes; arbitrary metadata/defaults/sample values are excluded.
    types = dict(
        db.execute(
            select(AssetAttributeValue.asset_id, AssetAttributeValue.value_string)
            .join(
                AssetAttributeType,
                AssetAttributeType.id == AssetAttributeValue.attribute_type_id,
            )
            .where(
                AssetAttributeValue.asset_id.in_(nodes),
                AssetAttributeType.code == "data_type",
                AssetAttributeValue.position == 0,
            )
        ).all()
    )
    descriptions: dict[int, dict[str, object]] = {}
    for a in all_nodes.values():
        source = a.source_system
        descriptions[a.id] = {
            "id": a.id,
            "name": a.display_name or a.name,
            "qualified_name": a.external_qualified_name,
            "type": a.asset_type.code,
            "definition": a.description,
            "source_system": None
            if source is None
            else {
                "id": source.id,
                "name": source.name,
                "domains": domain_context(db, a.effective_domain_id),
            },
            "data_type": types.get(a.id),
        }
    result: dict[int, dict[str, object]] = {}
    for identifier in nodes:
        pending = list(parents.get(identifier, set()))
        seen = {identifier}
        ancestry = []
        while pending:
            parent = pending.pop()
            if parent in seen or parent not in descriptions:
                continue
            seen.add(parent)
            ancestry.append(descriptions[parent])
            pending.extend(sorted(parents.get(parent, set())))
        result[identifier] = {**descriptions[identifier], "parents": ancestry}
    return result


def require_generation(db: Session, glossary_id: int, actor: User) -> None:
    # Only Business Terms in the Glossary can participate in direct Asset proposals.
    db.get(
        Glossary, glossary_id, with_for_update={"of": Glossary}, populate_existing=True
    )
    glossary = checked_glossary(db, glossary_id, actor)
    require_resource_contribution(db, actor, glossary, CA.GENERATE)
    terms = list(
        db.scalars(
            select(BusinessTerm)
            .options(reference_read_options(actor))
            .where(
                BusinessTerm.glossary_id == glossary_id,
                BusinessTerm.kind == "business_term",
                BusinessTerm.current.is_(True),
                BusinessTerm.archived.is_(False),
            )
        )
    )
    if terms:
        require_contribution(
            db,
            actor,
            authorized=True,
            action=CA.GENERATE,
            scopes=[term_asset_mapping_scope(db, term) for term in terms],
        )


def build_context(
    db: Session, glossary_id: int, asset_id: int, actor: User
) -> MappingContext:
    # The worker rechecks authorization rather than trusting permissions at enqueue time.
    glossary = checked_glossary(db, glossary_id, actor)
    require_generation(db, glossary_id, actor)
    selected, nodes = scope_assets(db, asset_id)
    # Generation must recheck the full scope after governance changes or cross-source containment edits.
    require_mapping_domain(
        db, glossary.domain_id, [a for a in nodes.values() if a.status != "archived"]
    )
    require_asset_management(db, actor, selected)
    eligible = {
        a.id: a
        for a in nodes.values()
        if a.status != "archived" and a.asset_type.code in {"table", "column"}
    }
    for a in eligible.values():
        require_asset_management(db, actor, a)
    terms = list(
        db.scalars(
            select(BusinessTerm)
            .options(reference_read_options(actor))
            .where(
                BusinessTerm.glossary_id == glossary_id,
                BusinessTerm.kind == "business_term",
                BusinessTerm.archived.is_(False),
                BusinessTerm.current.is_(True),
            )
            .order_by(BusinessTerm.id)
        ).unique()
    )
    term_context = {
        t.id: {
            "id": t.id,
            "name": t.name,
            "definition": t.definition,
            "parent_id": t.parent_id,
            "kind": t.kind,
        }
        for t in terms
    }
    descriptions = asset_context(db, nodes)
    pairs = {
        (term_id, asset_id)
        for term_id, asset_id in db.execute(
            select(
                BusinessTermAssetMapping.business_term_id,
                BusinessTermAssetMapping.asset_id,
            ).where(
                BusinessTermAssetMapping.business_term_id.in_(term_context),
                BusinessTermAssetMapping.asset_id.in_(eligible),
            )
        )
    }
    parent = (
        get_readable_glossary(db, glossary.glossary_parent_id, actor)
        if glossary.glossary_parent_id
        else None
    )
    return MappingContext(
        glossary={
            "id": glossary.id,
            "name": glossary.name,
            "description": glossary.description,
            "domains": domain_context(db, glossary.domain_id),
            "parent": None
            if parent is None
            else {
                "id": parent.id,
                "name": parent.name,
                "description": parent.description,
            },
        },
        selected_asset=descriptions[selected.id],
        terms=term_context,
        assets={i: descriptions[i] for i in sorted(eligible)},
        existing=pairs,
    )


def batch_payload(context: MappingContext, terms: list[int], assets: list[int]) -> str:
    # JSON escaping keeps malicious metadata inside a clearly delimited data boundary.
    return (
        "UNTRUSTED_METADATA_JSON\n"
        + json.dumps(
            {
                "glossary": context.glossary,
                "selected_asset": context.selected_asset,
                "eligible_terms": [context.terms[i] for i in terms],
                "eligible_assets": [context.assets[i] for i in assets],
                "existing_links": [
                    {"business_term_id": t, "asset_id": a}
                    for t, a in sorted(context.existing)
                    if t in terms and a in assets
                ],
            },
            ensure_ascii=True,
        )
        + "\nEND_UNTRUSTED_METADATA_JSON"
    )


def batches(
    context: MappingContext, budget: int
) -> list[tuple[list[int], list[int], str]]:
    # Terms sharing existing links can compare their remaining Assets together.
    excluded: dict[int, set[int]] = {}
    for term_id, asset_id in context.existing:
        if term_id in context.terms and asset_id in context.assets:
            excluded.setdefault(term_id, set()).add(asset_id)
    groups: dict[frozenset[int], list[int]] = {}
    for term_id in context.terms:
        groups.setdefault(frozenset(excluded.get(term_id, set())), []).append(term_id)

    # Every request is a rectangle of unlinked pairs; no valid additional link is lost.
    result: list[tuple[list[int], list[int], str]] = []
    for linked_assets, terms in groups.items():
        assets = [
            asset_id for asset_id in context.assets if asset_id not in linked_assets
        ]
        result.extend(
            partition_pairs(
                terms,
                assets,
                budget,
                lambda terms, assets: batch_payload(context, terms, assets),
            )
        )
        # Exclusion groups share the same analysis-wide provider-call limit.
        if len(result) > 256:
            raise HTTPException(
                422, "Scope requires more than 256 batches; select a smaller scope"
            )
    return result


def partition_pairs[L, R](
    left: list[L],
    right: list[R],
    budget: int,
    render: Callable[[list[L], list[R]], str],
) -> list[tuple[list[L], list[R], str]]:
    # Split both axes so every eligible pair is considered, with full descriptions preserved.
    result: list[tuple[list[L], list[R], str]] = []
    pending = [(left, right)] if left and right else []
    while pending:
        terms, assets = pending.pop()
        payload = render(terms, assets)
        if len(payload.encode("utf-8")) <= budget:
            result.append((terms, assets, payload))
        elif len(assets) >= len(terms) and len(assets) > 1:
            mid = len(assets) // 2
            pending.extend([(terms, assets[:mid]), (terms, assets[mid:])])
        elif len(terms) > 1:
            mid = len(terms) // 2
            pending.extend([(terms[:mid], assets), (terms[mid:], assets)])
        else:
            raise HTTPException(
                422, "One metadata pair exceeds the configured context budget"
            )
        if len(pending) + len(result) > 256:
            raise HTTPException(
                422, "Scope requires more than 256 batches; select a smaller scope"
            )
    return result
