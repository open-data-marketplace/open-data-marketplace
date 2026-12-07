"""Catalog worklists compose existing scope/domain rules without changing active policies."""

import json
from dataclasses import replace
from hashlib import sha256
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.authorization import policy as authorization
from app.connectors import create_default_registry
from app.core.database.locks import lock_transaction
from app.domains.model import Domain
from app.source_systems import catalog_editor_service, scan_service
from app.source_systems.catalog_conflicts import (
    conflicts,
    require_valid,
    validate_change,
)
from app.source_systems.catalog_schemas import (
    CatalogCounts,
    CatalogItem,
    CatalogMatch,
    CatalogMutation,
    CatalogOperation,
    CatalogRulePreview,
    CatalogRuleRead,
    CatalogWorklist,
    Category,
)
from app.source_systems.catalog_session_model import CatalogMutationReceipt
from app.source_systems.connection_service import _load
from app.source_systems.model import SourceSystem
from app.source_systems.scan_evaluator import EvaluationPolicy, evaluate, matches
from app.source_systems.scan_model import DiscoveredContainer, ScanPolicy
from app.source_systems.scan_schemas import (
    DomainRuleInput,
    PolicyInput,
    RuleTarget,
    ScopeRuleInput,
)
from app.source_systems.schemas import SourceSystemDataDomain
from app.users.model import User


def rows(
    db: Session, source: SourceSystem, evaluation: EvaluationPolicy
) -> list[CatalogItem]:
    # Mapping resolution stays independent of whether the connection currently scans the catalog.
    result = []
    registry = create_default_registry()
    for container in db.scalars(
        select(DiscoveredContainer)
        .where(
            DiscoveredContainer.source_system_id == source.id,
            DiscoveredContainer.kind == "catalog",
        )
        .order_by(DiscoveredContainer.id)
    ):
        chain = scan_service.chain_for_name(
            source, container.qualified_name, "catalog", registry=registry
        )
        decision = evaluate(evaluation, chain, source.data_domain_id)
        scope_actions = {
            r.action
            for r in evaluation.settings.scope_rules
            for node in chain
            if matches(r, node)
        }
        state: Category = (
            "conflicts"
            if decision.conflict
            else "excluded"
            if "exclude" in scope_actions
            else "needs_review"
            if decision.pending
            else "included"
            if "include" in scope_actions
            else "needs_review"
        )
        result.append(
            CatalogItem(
                id=container.id,
                name=container.name,
                identity=container.canonical_identity,
                state=state,
                decision=decision,
            )
        )
    return result


def logical_rules(
    settings: PolicyInput, inventory: list[CatalogItem]
) -> list[CatalogRuleRead]:
    # One key owns the complete scope/domain pair, including multiple exact selected names.
    result = []
    for key in dict.fromkeys(
        r.logical_key for r in settings.scope_rules if r.logical_key
    ):
        scopes = [r for r in settings.scope_rules if r.logical_key == key]
        domain = next((r for r in settings.domain_rules if r.logical_key == key), None)
        first = scopes[0]
        result.append(
            CatalogRuleRead(
                key=key,
                name=first.name,
                action=first.action,
                match=first.match,
                expression=first.pattern,
                names=[r.pattern for r in scopes],
                domain_kind=domain.action if domain else None,
                domain_id=domain.domain_id if domain else None,
                matching_catalogs=sum(
                    any(matches(r, _target(item)) for r in scopes) for item in inventory
                ),
            )
        )
    return result


def _target(item: CatalogItem):
    # Catalog identities stay qualified even though matching is intentionally against the original name.
    from app.source_systems.scan_schemas import ContainerInput

    return ContainerInput(
        kind="catalog", name=item.name, canonical_identity=item.identity
    )


def worklist(
    db: Session,
    actor: User,
    source_id: int,
    policy_id: int,
    category: Category,
    search: str,
    offset: int,
    limit: int | None,
    *,
    proposal: CatalogOperation | None = None,
) -> CatalogWorklist:
    # Search and pagination never change the global resolution denominator.
    from app.source_systems.filter_group_service import connection_conflicts

    # Complete snapshots serialize with source-policy writers so their rules and revision agree.
    source, _ = _load(source_id, db, actor, for_update=limit is None)
    record = scan_service.get_policy(db, source_id, policy_id)
    evaluation = scan_service.policy_settings(db, record)
    if proposal is not None:
        # Local work is evaluated as a complete candidate, without writing shared draft rules.
        if proposal.operation != "restore":
            raise HTTPException(
                422, "A catalog snapshot requires the complete candidate policy"
            )
        _, settings, _ = proposed(db, source, record, proposal)
        scan_service._authority(db, actor, settings)
        evaluation = replace(
            evaluation, settings=settings, scope_rule_ids=(), domain_rule_ids=()
        )
    inventory = rows(db, source, evaluation)
    counts = CatalogCounts(all=len(inventory))
    for item in inventory:
        setattr(counts, item.state, getattr(counts, item.state) + 1)
    counts.resolved = counts.included + counts.excluded
    filtered = [
        item
        for item in inventory
        if (category == "all" or item.state == category)
        and search.casefold() in item.name.casefold()
    ]
    return CatalogWorklist(
        policy=scan_service.read_policy(db, record),
        items=filtered[offset : offset + limit if limit is not None else None],
        total=len(filtered),
        counts=counts,
        rules=logical_rules(evaluation.settings, inventory),
        domains=[
            SourceSystemDataDomain(id=d.id, name=d.name)
            for d in db.scalars(select(Domain).order_by(Domain.name))
            if authorization.can_manage_catalog_domain(db, actor, d.id)
        ],
        enabled=evaluation.settings.catalog_review_enabled,
        delegated_rule_keys=[
            group.source_rule_key
            for group in evaluation.delegation.groups
            if group.source_rule_key is not None
        ]
        if evaluation.delegation
        else [],
        delegated_domain_ids=[
            group.domain_id
            for group in evaluation.delegation.groups
            if group.domain_id is not None
        ]
        if evaluation.delegation
        else [],
        validation=conflicts(
            evaluation.settings,
            tuple(item.name for item in inventory),
        )
        + connection_conflicts(db, source, evaluation.settings),
    )


def proposed(
    db: Session,
    source: SourceSystem,
    record: ScanPolicy,
    data: CatalogOperation,
    *,
    current: bool = False,
) -> tuple[PolicyInput, PolicyInput, list[RuleTarget]]:
    # Revision checks also protect Undo and conversion from overwriting a later editor.
    if record.status != "draft" or record.revision != data.revision:
        raise HTTPException(409, "The draft changed. Reload before saving or undoing.")
    old = scan_service.policy_settings(
        db, record, compose=False, current=current
    ).settings
    scan_service.require_catalog_rule_keys(
        source,
        data.restore
        if data.operation == "restore" and data.restore is not None
        else old,
    )
    next_settings = old.model_copy(deep=True)
    targets: list[RuleTarget] = []
    if data.operation == "convert":
        next_settings.catalog_review_enabled, next_settings.default_scan_action = (
            True,
            "exclude",
        )
    elif data.operation == "restore":
        if data.restore is None:
            raise HTTPException(422, "Undo requires the prior draft snapshot")
        next_settings = data.restore
    else:
        if not old.catalog_review_enabled:
            raise HTTPException(
                409,
                "Preview and explicitly convert this legacy draft before adding catalog rules",
            )
        if data.key is not None and not any(
            r.logical_key == data.key for r in old.scope_rules
        ):
            raise HTTPException(404, "Catalog rule not found")
        if data.operation == "delete" and data.key is None:
            raise HTTPException(422, "Choose a catalog rule to delete")
        targets = (
            [r for r in old.scope_rules if r.logical_key == data.key]
            if data.key
            else []
        )
        next_settings.scope_rules = [
            r for r in old.scope_rules if not data.key or r.logical_key != data.key
        ]
        next_settings.domain_rules = [
            r for r in old.domain_rules if not data.key or r.logical_key != data.key
        ]
        if data.operation == "upsert":
            rule = data.rule
            if rule is None:
                raise HTTPException(422, "A catalog rule is required")
            names = rule.names or [rule.expression]
            if rule.container_ids:
                containers = list(
                    db.scalars(
                        select(DiscoveredContainer).where(
                            DiscoveredContainer.source_system_id == source.id,
                            DiscoveredContainer.kind == "catalog",
                            DiscoveredContainer.id.in_(rule.container_ids),
                        )
                    )
                )
                if len(containers) != len(rule.container_ids):
                    raise HTTPException(
                        422, "Every selected catalog must belong to this source"
                    )
                current_rows = {
                    item.id: item
                    for item in rows(
                        db, source, scan_service.policy_settings(db, record)
                    )
                }
                if rule.action == "include" and any(
                    current_rows[c.id].decision.platform_locked
                    or current_rows[c.id].decision.filter_group_id is not None
                    for c in containers
                ):
                    raise HTTPException(
                        422,
                        "The selection includes platform-locked or delegated catalogs",
                    )
                names = [c.name for c in containers]
            key = data.key or str(uuid4())
            targets = []
            for name in names:
                target = ScopeRuleInput(
                    name=rule.name,
                    kind="catalog",
                    match=rule.match,
                    pattern=name,
                    enabled=True,
                    logical_key=key,
                    action=rule.action,
                )
                targets.append(target)
                next_settings.scope_rules.append(target)
                if rule.action == "include":
                    assert rule.domain_kind is not None
                    next_settings.domain_rules.append(
                        DomainRuleInput(
                            **target.model_dump(exclude={"action"}),
                            action=rule.domain_kind,
                            domain_id=rule.domain_id,
                        )
                    )
    # Validate complete linked operations before either previewing or persisting their effect.
    try:
        validated = PolicyInput.model_validate(next_settings.model_dump())
    except ValidationError as error:
        raise HTTPException(
            422,
            "The complete draft exceeds policy limits or contains invalid catalog rules",
        ) from error
    return old, validated, targets


def impact(
    db: Session,
    source: SourceSystem,
    record: ScanPolicy,
    data: CatalogOperation,
    settings: PolicyInput,
    targets: list[RuleTarget],
    offset: int,
    limit: int,
    *,
    current: bool = False,
) -> CatalogRulePreview:
    # Compare authoritative before/after decisions; matching alone is not proof that an item becomes resolved.
    baseline = scan_service.policy_settings(db, record, current=current)
    candidate = replace(
        baseline, settings=settings, domain_rule_ids=(), scope_rule_ids=()
    )
    before = {item.id: item for item in rows(db, source, baseline)}
    after = rows(db, source, candidate)
    matching = [
        item
        for item in after
        if not targets or any(matches(rule, _target(item)) for rule in targets)
    ]
    resolved = {"included", "excluded"}
    newly = sum(
        before[item.id].state not in resolved and item.state in resolved
        for item in matching
    )
    already = sum(before[item.id].state in resolved for item in matching)
    # A new exclusion is a successful decision, not an inclusion blocked by its own lock.
    blocked = sum(
        bool(data.rule and data.rule.action == "include")
        and (item.decision.platform_locked or item.decision.filter_group_id is not None)
        for item in matching
    )
    leaving = changes = 0
    if not settings.catalog_review_enabled:
        registry = create_default_registry()
        for asset in db.scalars(
            select(Asset)
            .where(Asset.source_system_id == source.id)
            .execution_options(include_excluded_assets=True)
        ):
            chain = scan_service.chain_for_name(
                source,
                asset.external_qualified_name,
                asset.asset_type.code,
                registry=registry,
            )
            old, new = (
                evaluate(baseline, chain, source.data_domain_id),
                evaluate(candidate, chain, source.data_domain_id),
            )
            leaving += old.eligible and not new.eligible
            changes += (
                asset.data_domain_id is None
                and asset.assignment_mode == "inherited"
                and (old.domain_kind, old.domain_id) != (new.domain_kind, new.domain_id)
            )
    validation = validate_change(
        settings,
        baseline.settings,
        tuple(item.name for item in after),
    )
    from app.source_systems.filter_group_service import connection_conflicts

    validation.extend(connection_conflicts(db, source, settings))
    return CatalogRulePreview(
        revision=record.revision,
        matching=len(matching),
        newly_resolved=newly,
        already_resolved=already,
        conflicts=sum(item.state == "conflicts" for item in matching),
        blocked=blocked,
        leaving_assets=None if settings.catalog_review_enabled else leaving,
        domain_changes=None if settings.catalog_review_enabled else changes,
        items=[
            CatalogMatch(
                id=item.id,
                name=item.name,
                before=before[item.id].state,
                after=item.state,
                explanation=item.decision.explanation,
            )
            for item in matching[offset : offset + limit]
        ],
        offset=offset,
        limit=limit,
        validation=validation,
        valid=not any(issue.blocking for issue in validation),
    )


def preview_operation(
    db: Session,
    actor: User,
    source_id: int,
    policy_id: int,
    data: CatalogOperation,
    offset: int,
    limit: int,
) -> CatalogRulePreview:
    # Preview is read-only and cannot advance the draft revision or resolve the worklist.
    source, _ = _load(source_id, db, actor)
    record = scan_service.get_policy(db, source_id, policy_id)
    _, settings, targets = proposed(db, source, record, data)
    scan_service._authority(db, actor, settings)
    return impact(db, source, record, data, settings, targets, offset, limit)


def save_operation(
    db: Session, actor: User, source_id: int, policy_id: int, data: CatalogOperation
) -> CatalogMutation:
    # The source lock serializes revision checks, conflict validation, rule writes, buffer clearing and receipts.
    lock_transaction(db.connection(), f"filter-group-configuration:{source_id}")
    source, _ = _load(source_id, db, actor, for_update=True)
    payload = json.dumps(
        data.model_dump(mode="json", exclude={"request_id"}),
        sort_keys=True,
        separators=(",", ":"),
    )
    fingerprint = sha256(payload.encode()).hexdigest()
    request_id = str(data.request_id) if data.request_id else fingerprint
    record = scan_service.get_policy(db, source_id, policy_id, for_update=True)
    statement = select(CatalogMutationReceipt).where(
        CatalogMutationReceipt.policy_id == policy_id,
        CatalogMutationReceipt.source_system_id == source_id,
        CatalogMutationReceipt.user_id == actor.id,
        CatalogMutationReceipt.request_id == request_id,
    )
    # A committed retry necessarily advances the policy revision. Only that recovery lookup needs a current lock.
    receipt = db.scalar(
        statement.with_for_update()
        if record.revision != data.revision or record.status != "draft"
        else statement
    )
    if receipt:
        if receipt.request_hash != fingerprint:
            raise HTTPException(
                409,
                "This retry identifier belongs to a different operation. Reload before retrying.",
            )
        return CatalogMutation.model_validate(receipt.response)
    previous, settings, targets = proposed(db, source, record, data, current=True)
    scan_service._authority(db, actor, settings)
    change = impact(db, source, record, data, settings, targets, 0, 10, current=True)
    require_valid(change.validation)
    saved = scan_service.save_draft(
        db, actor, source_id, settings, policy_id, data.revision, commit=False
    )
    editor = (
        catalog_editor_service.clear_for_mutation(
            db, actor, source_id, policy_id, data.editor_revision, saved.revision
        )
        if data.editor_revision is not None
        else None
    )
    response = CatalogMutation(
        policy=saved, previous=previous, impact=change, editor=editor
    )
    db.add(
        CatalogMutationReceipt(
            source_system_id=source_id,
            policy_id=policy_id,
            user_id=actor.id,
            request_id=request_id,
            request_hash=fingerprint,
            response=response.model_dump(mode="json"),
        )
    )
    try:
        db.commit()
    except IntegrityError as caught:
        db.rollback()
        raise HTTPException(
            409,
            "This operation identifier was already used. Reload the current draft before retrying.",
        ) from caught
    return response
