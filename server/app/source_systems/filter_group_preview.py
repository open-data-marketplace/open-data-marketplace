"""Side-effect-free candidate evaluation over bounded metadata inventory."""

from dataclasses import replace
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors import create_default_registry
from app.source_systems import filter_group_service as service
from app.source_systems.filter_group_schemas import (
    FilterPreviewAsset,
    FilterPreviewInput,
    FilterPreviewRead,
    FilterPreviewSet,
)
from app.source_systems.scan_evaluator import evaluate, matches
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.scan_schemas import FilterGroupPolicyInput
from app.source_systems.scan_service import chain_for_name
from app.users.model import User

PREVIEW_INVENTORY_LIMIT = 50_000


def preview_filter(
    db: Session, user: User, source_id: int, group_id: int, data: FilterPreviewInput
) -> FilterPreviewRead:
    # Source access never substitutes for this group's explicit metadata permissions.
    source, group = service.group_for(db, user, source_id, group_id)
    if data.policy_id:
        row = service.policy_for(db, source_id, group_id, data.policy_id, user)
    else:
        # Local preview starts from the active saved version; abandoned legacy drafts never affect it.
        row = (
            service.policy_for(db, source_id, group_id, group.active_policy_id, user)
            if group.active_policy_id
            else None
        )
    settings = (
        FilterGroupPolicyInput.model_validate(row.settings)
        if row
        else FilterGroupPolicyInput()
    )
    candidate = data.candidate.model_copy(deep=True)
    if data.existing_filter_id:
        index = next(
            (
                i
                for i, rule in enumerate(settings.scope_rules)
                if rule.id == data.existing_filter_id
            ),
            None,
        )
        if index is None:
            raise HTTPException(
                409,
                "This filter is no longer in the selected filter version; reload it before previewing",
            )
        candidate.id = data.existing_filter_id
        settings.scope_rules[index] = candidate
    else:
        if len(settings.scope_rules) >= 500:
            raise HTTPException(
                422,
                "This filter set already contains 500 filters; edit or remove a filter before adding another",
            )
        candidate.id = None
        settings.scope_rules.append(candidate)
    # Validate the replacement exactly as Save does, without flushing, auditing, or creating drafts.
    settings = FilterGroupPolicyInput.model_validate(settings.model_dump(mode="json"))
    service.validate_settings(db, source, group, settings)
    policy = service.evaluation(db, source)
    assert policy.delegation is not None
    policy = replace(
        policy,
        delegation=policy.delegation.model_copy(
            update={
                "groups": [
                    item.model_copy(update={"settings": settings})
                    if item.group_id == group_id
                    else item
                    for item in policy.delegation.groups
                ]
            }
        ),
    )
    profile = create_default_registry().configuration(source.source_type)
    namespaces = tuple(profile.container_kinds) if profile else ()
    target = candidate.kind
    namespace_label = (
        "Database"
        if "database" in namespaces and "schema" not in namespaces
        else "Schema"
    )
    population = {
        "catalog": "Known catalogs",
        "schema": "Known schemas",
        "database": "Known databases",
        "table": "Known tables and views",
    }[target] + " within the inherited catalog scope"
    counts = {"included": 0, "excluded": 0}
    samples: dict[str, list[FilterPreviewAsset]] = {"included": [], "excluded": []}
    complete = True
    seen_scope = False
    known_parents: set[str] = set()
    snapshot_at: datetime | None = None
    # One streamed ordered query supplies both counts and samples from the same metadata snapshot.
    statement = (
        select(DiscoveredContainer)
        .where(
            DiscoveredContainer.source_system_id == source_id,
            DiscoveredContainer.kind.in_(
                [*namespaces, "table", "view"] if target == "table" else namespaces
            ),
        )
        .order_by(DiscoveredContainer.canonical_identity)
        .limit(PREVIEW_INVENTORY_LIMIT + 1)
        .execution_options(yield_per=500)
    )
    for position, metadata in enumerate(db.scalars(statement)):
        if position == PREVIEW_INVENTORY_LIMIT:
            complete = False
            break
        chain = chain_for_name(
            source, metadata.qualified_name, metadata.kind, container_kinds=namespaces
        )
        if not chain:
            continue
        decision = evaluate(policy, chain, source.data_domain_id)
        if decision.filter_group_id != group_id:
            continue
        seen_scope = True
        # Missing namespace observations make descendant coverage unknown, even if some tables are known.
        if any(
            node.kind != "table" and node.canonical_identity not in known_parents
            for node in chain[:-1]
        ):
            complete = False
        if metadata.kind in namespaces:
            known_parents.add(metadata.canonical_identity)
        snapshot_at = (
            max(snapshot_at, metadata.last_seen_at)
            if snapshot_at
            else metadata.last_seen_at
        )
        if metadata.kind in namespaces and not metadata.enumeration_complete:
            complete = False
        if metadata.kind not in ({"table", "view"} if target == "table" else {target}):
            continue
        state = "included" if decision.eligible else "excluded"
        counts[state] += 1
        if len(samples[state]) >= 25:
            continue
        # Mandatory source filters take attribution precedence over the winning delegated filter.
        hit = next(
            (
                (rule.name, node)
                for node in chain
                for rule in policy.settings.scope_rules
                if rule.action == "exclude" and matches(rule, node)
            ),
            None,
        )
        if hit is None and decision.group_rule_index is not None:
            rule = settings.scope_rules[decision.group_rule_index]
            node = next((node for node in chain if matches(rule, node)), None)
            if node is not None:
                hit = (rule.name, node)
        components = {node.kind: node.name for node in chain}
        samples[state].append(
            FilterPreviewAsset(
                identity=metadata.canonical_identity,
                catalog=components.get("catalog"),
                namespace=components.get("schema") or components.get("database"),
                name=metadata.name,
                matched_by=hit[0]
                if hit
                else "Source inclusion and assignment"
                if decision.eligible
                else "Source rule requires review",
                inherited=bool(
                    hit and hit[1].canonical_identity != chain[-1].canonical_identity
                ),
            )
        )
    complete = complete and seen_scope
    return FilterPreviewRead(
        target=target,
        namespace_label=namespace_label,
        population=population,
        complete=complete,
        notice=None
        if complete
        else "Metadata is incomplete or the preview limit was reached. Counts cover known records only; full totals are unavailable.",
        snapshot_at=snapshot_at,
        policy_id=row.id if row else None,
        policy_revision=row.revision if row else None,
        excluded=FilterPreviewSet(
            count=counts["excluded"] if complete else None,
            known_count=counts["excluded"],
            items=samples["excluded"],
        ),
        included=FilterPreviewSet(
            count=counts["included"] if complete else None,
            known_count=counts["included"],
            items=samples["included"],
        ),
    )
