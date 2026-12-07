"""Server-evaluated inventory pages and retained-Asset review evidence."""

from collections import Counter
from datetime import datetime
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import connectors
from app.assets.model import Asset
from app.source_systems import scan_service as service
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.scan_evaluator import evaluate, matches
from app.source_systems.scan_model import ScanPolicy
from app.source_systems.scan_schemas import (
    AssetImpact,
    AssetImpactPage,
    ContainerInput,
    Decision,
    DecisionSummary,
    DomainAssignmentSummary,
)
from app.users.model import User


class ContainerDecision(ContainerInput):
    # Configuration retains excluded names and their exact parent independently of Assets.
    id: int
    external_id: str | None
    first_seen_at: datetime
    last_seen_at: datetime
    enumeration_complete: bool
    catalog_only: bool = False
    discovery_run_id: int | None
    imported_asset_id: int | None
    parent_id: int | None
    children_count: int
    state: Literal["included", "excluded", "pending", "conflicting"]
    newly_discovered: bool
    pending_reason: Literal["review", "enumeration"] | None = None
    assignment_source: str
    decision: Decision


class ContainerPage(BaseModel):
    items: list[ContainerDecision]
    total: int
    summary: DecisionSummary
    domain_summary: list[DomainAssignmentSummary]


def container_decisions(
    db: Session,
    source: SourceSystem,
    record: ScanPolicy,
    *,
    kind: Literal["catalog", "database", "schema"] | None = None,
) -> ContainerPage:
    # Every screen uses the worker evaluator; no client-side rule precedence is needed.
    evaluation = service.policy_settings(db, record)
    inventory = [
        row
        for row in service.inventory(db, source.id)
        if kind is None or row.kind == kind
    ]
    # Names-only catalog requests do not claim child completeness or impose a false review hold.
    run_ids = {
        row.discovery_run_id for row in inventory if row.discovery_run_id is not None
    }
    catalog_runs = {
        run_id
        for run_id, scope in db.execute(
            select(SourceSystemSyncRun.id, SourceSystemSyncRun.scope_json).where(
                SourceSystemSyncRun.id.in_(run_ids)
            )
        )
        if scope
        and isinstance(effective := scope.get("effective"), dict)
        and effective.get("catalogs_only") is True
    }
    children = Counter(row.parent_id for row in inventory)
    latest = db.scalar(
        select(SourceSystemSyncRun)
        .where(SourceSystemSyncRun.source_system_id == source.id)
        .order_by(SourceSystemSyncRun.id.desc())
        .limit(1)
    )
    summary = DecisionSummary()
    domains: dict[tuple[str, int | None], DomainAssignmentSummary] = {}
    rows = []
    registry = connectors.create_default_registry()
    for container in inventory:
        catalog_only = (
            container.kind == "catalog" and container.discovery_run_id in catalog_runs
        )
        chain = service.chain_for_name(
            source, container.qualified_name, container.kind, registry=registry
        )
        decision = evaluate(evaluation, chain, source.data_domain_id)
        # A name with no explicit scope decision remains pending review but is excluded safely.
        decided = any(
            matches(rule, ancestor)
            for rule in evaluation.settings.scope_rules
            for ancestor in chain
        )
        pending_review = decision.pending or (
            decision.filter_group_id is None
            and record.default_scan_action == "exclude"
            and not decided
        )
        pending_reason = (
            "review"
            if pending_review
            else "enumeration"
            if decision.eligible
            and not container.enumeration_complete
            and not catalog_only
            else None
        )
        state = (
            "conflicting"
            if decision.conflict
            else "pending"
            if pending_review
            else "excluded"
            if not decision.eligible
            else "pending"
            if pending_reason
            else "included"
        )
        if pending_review:
            decision.explanation.append(
                "Excluded by default; pending an explicit scan decision"
            )
        setattr(summary, state, getattr(summary, state) + 1)
        summary.unmapped += decision.domain_kind == "unassigned"
        newly = bool(
            latest
            and container.first_seen_at >= (latest.started_at or latest.created_at)
        )
        summary.newly_discovered += newly
        rule = next(
            (
                rule
                for rule, identity in zip(
                    evaluation.settings.domain_rules,
                    evaluation.domain_rule_ids,
                    strict=True,
                )
                if identity == decision.domain_rule_id
            ),
            None,
        )
        origin = (
            f"{'Inherited' if rule.kind != container.kind else rule.match.title() + ' rule'} · {rule.name}"
            if rule
            else "Conflicting rules"
            if decision.conflict
            else "Source default"
            if record.unmatched_domain_action == "source_default"
            else "Policy default"
        )
        if decision.filter_group_id is not None:
            origin = f"Filter Group {decision.filter_group_id} · policy {decision.group_policy_id or 'pending'}"
        rows.append(
            ContainerDecision(
                **ContainerInput.model_validate(container).model_dump(
                    exclude={"parent_identity"}
                ),
                parent_identity=container.qualified_name.rsplit("/", 1)[0]
                if container.parent_id
                else None,
                id=container.id,
                external_id=container.external_id,
                first_seen_at=container.first_seen_at,
                last_seen_at=container.last_seen_at,
                enumeration_complete=container.enumeration_complete,
                catalog_only=catalog_only,
                discovery_run_id=container.discovery_run_id,
                imported_asset_id=container.imported_asset_id,
                parent_id=container.parent_id,
                children_count=children[container.id],
                state=state,
                pending_reason=pending_reason if state == "pending" else None,
                newly_discovered=newly,
                assignment_source=origin,
                decision=decision,
            )
        )
        # Assignment totals cover eligible names, with conflicts separately held out of import.
        if decision.eligible:
            key = (decision.domain_kind, decision.domain_id)
            group = domains.setdefault(
                key,
                DomainAssignmentSummary(
                    domain_kind=decision.domain_kind, domain_id=decision.domain_id
                ),
            )
            field = {
                "catalog": "catalogs",
                "database": "databases",
                "schema": "schemas",
            }[container.kind]
            setattr(group, field, getattr(group, field) + 1)
    return ContainerPage(
        items=rows,
        total=len(rows),
        summary=summary,
        domain_summary=list(domains.values()),
    )


def describe_asset_impact(
    asset: Asset, decision: Decision, previous: Decision | None = None
) -> AssetImpact:
    # Domain reassignment preserves explicit overrides and the person already accountable for an Asset.
    inherited = asset.data_domain_id is None and asset.assignment_mode == "inherited"
    current = (asset.resolved_domain_kind, asset.effective_domain_id)
    proposed = (decision.domain_kind, decision.domain_id)
    changed = current != proposed
    # An already-preserved exception is relevant only when this policy changes its inherited assignment.
    rule_changed = (
        previous is None or (previous.domain_kind, previous.domain_id) != proposed
    )
    exceptions = []
    if changed and not inherited and rule_changed:
        exceptions.append("Explicit Data Domain assignment is preserved")
    if changed and asset.data_owner_id is not None and (inherited or rule_changed):
        exceptions.append(
            "Named Data asset owner is preserved; review the ownership handover"
        )
    return AssetImpact(
        id=asset.id,
        name=asset.name,
        qualified_name=asset.external_qualified_name,
        current_domain_kind=current[0],
        current_domain_id=current[1],
        new_domain_kind=proposed[0] if inherited else current[0],
        new_domain_id=proposed[1] if inherited else current[1],
        proposed_domain_kind=proposed[0],
        proposed_domain_id=proposed[1],
        ownership_exception="; ".join(exceptions) or None,
        data_owner_id=asset.data_owner_id,
        reason="; ".join(decision.explanation),
    )


def populate_impact_owners(items: list[AssetImpact], db: Session) -> None:
    # Resolve only owners of authorized impact rows, with one bounded directory lookup per page.
    ids = {item.data_owner_id for item in items if item.data_owner_id is not None}
    if not ids:
        return
    owners = {
        user.id: user for user in db.scalars(select(User).where(User.id.in_(ids)))
    }
    for item in items:
        owner = (
            owners.get(item.data_owner_id) if item.data_owner_id is not None else None
        )
        if owner is not None:
            item.data_owner_name = (
                owner.display_name
                or " ".join(part for part in (owner.firstname, owner.lastname) if part)
                or owner.username
            )


def asset_impacts(
    db: Session,
    source: SourceSystem,
    record: ScanPolicy,
    category: str,
    offset: int,
    limit: int,
) -> AssetImpactPage:
    # Explicit Asset overrides survive policy changes; only inherited assignments are recalculated.
    evaluation = service.policy_settings(db, record)
    active = (
        db.get(ScanPolicy, source.active_scan_policy_id)
        if source.active_scan_policy_id
        else None
    )
    current = service.policy_settings(db, active)
    items = []
    registry = connectors.create_default_registry()
    for asset in db.scalars(
        select(Asset)
        .where(Asset.source_system_id == source.id)
        .order_by(Asset.id)
        .execution_options(**service.ALL_ASSETS)
    ):
        chain = service.chain_for_name(
            source,
            asset.external_qualified_name,
            asset.asset_type.code,
            registry=registry,
        )
        decision = evaluate(evaluation, chain, source.data_domain_id)
        inherited = (
            asset.data_domain_id is None and asset.assignment_mode == "inherited"
        )
        new_kind = decision.domain_kind if inherited else asset.resolved_domain_kind
        new_id = decision.domain_id if inherited else asset.effective_domain_id
        changed = (asset.resolved_domain_kind, asset.effective_domain_id) != (
            new_kind,
            new_id,
        )
        leaving = asset.scan_eligible and not decision.eligible
        impact = describe_asset_impact(
            asset, decision, evaluate(current, chain, source.data_domain_id)
        )
        if (
            (category == "domain_changes" and not changed)
            or (category == "leaving_scope" and not leaving)
            or (category == "ownership_exceptions" and not impact.ownership_exception)
        ):
            continue
        impact.container_name = chain[-1].name if chain else None
        items.append(impact)
    page = items[offset : offset + limit]
    populate_impact_owners(page, db)
    return AssetImpactPage(items=page, total=len(items))
