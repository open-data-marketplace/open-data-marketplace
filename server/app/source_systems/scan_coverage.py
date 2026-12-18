"""Record coverage from the pinned scan policy and observed discovery evidence."""

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.errors import ConnectorError
from app.connectors.models import DiscoveryEnumeration, complete_column_population
from app.source_systems.model import SourceSystem
from app.source_systems.scan_context import RunContext, namespace_chain
from app.source_systems.scan_evaluator import evaluate, matches
from app.source_systems.scan_model import DiscoveredContainer, ScanPolicy
from app.source_systems.scan_service import chain_for_name

WARNING = "Some requested metadata could not be retrieved. Review the scan diagnostics for details."


def build_scope_record(
    context: RunContext, scope_roots: set[str], warning: bool
) -> dict[str, JsonValue]:
    # Store routing and display evidence for the scope pinned to this run.
    type_codes: list[JsonValue] = [code for code in context.policy.included_types]
    effective: dict[str, JsonValue] = {
        "connector_type": context.configuration.connector_type,
        "asset_type_codes": type_codes,
        "include_tables": context.scope.include_tables,
        "include_views": context.scope.include_views,
        "include_columns": context.scope.include_columns,
    }
    if (
        context.discovery_mode == "staged"
        and (context.performance_settings or {}).get("compact_progress") is True
    ):
        # Accepted populations retain observed roots; an empty list must not pretend the selected scope was empty.
        effective["observed_roots_storage"] = "accepted_staging"
    else:
        effective[context.policy.root_scope_name] = list(sorted(scope_roots))
    return {
        **(
            {"unity_discovery_mode": context.discovery_mode}
            if context.configuration.connector_type == "unity_catalog"
            else {}
        ),
        "requested": context.scope.model_dump(mode="json"),
        "execution": {
            "generation": context.lease.generation,
            "lease_seconds": context.lease.seconds,
        },
        "effective": effective,
        "warnings": [WARNING] if warning else [],
    }


def record_container_coverage(
    db: Session,
    context: RunContext,
    container: DiscoveredContainer,
    enumerations: list[DiscoveryEnumeration],
    complete: bool,
    warning: bool,
    *,
    source: SourceSystem | None = None,
) -> None:
    # One inventory generation is certified only from current explicit coverage and pinned authority.
    technical = container.kind in {"table", "view"}
    if technical and (
        context.job_kind == "discovery"
        or container.kind not in context.policy.included_types
    ):
        return
    retained_unity_relation = (
        technical
        and context.configuration.connector_type == "unity_catalog"
        and container.discovery_run_id != context.run_id
    )
    if retained_unity_relation and (
        not context.scope.include_columns
        or not container.enumeration_complete
        or not any(
            item.status
            in {"incomplete", "forbidden", "unavailable", "failed", "cancelled"}
            and item.container_identity is not None
            and container.qualified_name.startswith(item.container_identity + "/")
            and (
                container.kind in item.asset_type_codes
                or "schema" in item.asset_type_codes
            )
            for item in enumerations
        )
    ):
        # Limited visibility can hide a retained table without invalidating its last column receipt.
        return
    if (
        not technical
        and not enumerations
        and container.discovery_run_id != context.run_id
    ):
        return
    if enumerations or technical:
        try:
            # A failed parent must invalidate stale child coverage, while a narrow request leaves other scopes alone.
            context.policy.scope_root(container.qualified_name)
        except ConnectorError:
            return
    chain = chain_for_name(
        source if source is not None else db.get_one(SourceSystem, context.source_id),
        container.qualified_name,
        container.kind,
    )
    excluded = any(
        rule.action == "exclude" and matches(rule, node)
        for node in chain
        for rule in context.evaluation.settings.scope_rules
    )
    delegated = evaluate(context.evaluation, chain, context.source_domain_id)
    held = (
        context.evaluation.catalog_opt_in or delegated.filter_group_id is not None
    ) and not delegated.eligible
    if excluded or held:
        # Scope evidence explains skipped discovery without importing an excluded Asset.
        diagnostics: dict[str, JsonValue] = {
            "state": "excluded",
            "run_id": context.run_id,
            "explanation": [*delegated.explanation],
            "filter_group_id": delegated.filter_group_id,
            "filter_group_policy_id": delegated.group_policy_id,
            "filter_group_rule_index": delegated.group_rule_index,
        }
        container.diagnostics = diagnostics
    if retained_unity_relation:
        # A failed requested parent invalidates stale coverage without changing the retained Asset.
        if not excluded and not held:
            container.enumeration_complete = False
        return
    if technical:
        # Positive import and column-population coverage are separate prerequisites.
        container.enumeration_complete = (
            context.job_kind == "sync"
            and context.scope.include_columns
            and container.discovery_run_id == context.run_id
            and container.imported_asset_id is not None
            and delegated.eligible
            and complete_column_population(container.qualified_name, enumerations)
        )
        return
    coverage = [
        item
        for item in enumerations
        if item.container_identity == container.qualified_name
    ]
    container.enumeration_complete = (
        (
            coverage[-1].status == "complete"
            if coverage
            else complete and not warning and not enumerations
        )
        and not excluded
        and not held
    )


def catalog_scan_scope(db: Session, context: RunContext) -> dict[str, JsonValue]:
    # Only this run's observed names count; retained inventory is not proof of current discovery.
    source = db.get_one(SourceSystem, context.source_id)
    decisions: dict[str, JsonValue] = {}
    for container in db.scalars(
        select(DiscoveredContainer).where(
            DiscoveredContainer.source_system_id == context.source_id,
            DiscoveredContainer.discovery_run_id == context.run_id,
            DiscoveredContainer.kind == "catalog",
        )
    ):
        chain = namespace_chain(context, source, container.qualified_name, "catalog")
        decision = evaluate(context.evaluation, chain, context.source_domain_id)
        decisions[container.name] = (
            "excluded"
            if decision.platform_locked
            else "conflicts"
            if decision.conflict
            else "included"
            if decision.eligible
            else "unmatched"
        )
    rules = [
        rule
        for rule in context.evaluation.settings.scope_rules
        if rule.enabled and rule.kind == "catalog"
    ]
    include_count = len(
        {
            rule.logical_key or str(index)
            for index, rule in enumerate(rules)
            if rule.action == "include"
        }
    )
    exclude_count = len(
        {
            rule.logical_key or str(index)
            for index, rule in enumerate(rules)
            if rule.action == "exclude"
        }
    )
    selected: list[JsonValue] = [
        name for name in sorted(decisions) if decisions[name] == "included"
    ]
    published = (
        db.get(ScanPolicy, context.scan_policy_id) if context.scan_policy_id else None
    )
    return {
        "published_policy_id": context.scan_policy_id,
        "published_policy_version": published.version if published else None,
        "published_include_rule_count": include_count,
        "published_exclude_rule_count": exclude_count,
        "discovered_catalog_count": len(decisions),
        "eligible_count": len(selected),
        "excluded_count": sum(state == "excluded" for state in decisions.values()),
        "unmatched_count": sum(state == "unmatched" for state in decisions.values()),
        "conflict_count": sum(state == "conflicts" for state in decisions.values()),
        "selected_catalogs": selected,
        "decisions": decisions,
        "no_op_reason": None if selected else "no_eligible_catalogs",
        "message": (
            f"{len(selected)} catalogs eligible for asset scanning."
            if selected
            else "No catalogs are eligible for asset scanning. Review catalog access and exclusions."
            if context.evaluation.scan_all_catalogs
            else "No catalogs are eligible for asset scanning. Publish a catalog Include rule with a Data Domain assignment, or enable Scan all catalogs and assets."
            if not include_count
            else "No catalogs are eligible for asset scanning. Review published catalog mappings, Data Domain assignments and exclusions."
        ),
    }
