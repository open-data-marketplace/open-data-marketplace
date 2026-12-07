"""Authorized scan-policy review, publication and inventory reconciliation."""

from collections.abc import Iterator
from datetime import datetime
from hashlib import sha256
from typing import Literal
from urllib.parse import unquote

from fastapi import HTTPException
from pydantic import TypeAdapter
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified, set_committed_value

from app import connectors
from app.assets.history_service import (
    finalize_history_unit,
    stage_existing_many,
)
from app.assets.model import Asset
from app.assets.service import _utcnow
from app.assets.source_batch import MAX_KEYS, current_batch
from app.audit.service import set_audit_actor
from app.authorization import policy as authorization
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
)
from app.connectors.errors import ConnectorDiscoveryError
from app.connectors.models import DiscoveredAsset
from app.core.database.locks import lock_transaction
from app.core.database.timestamps import preserve_updated_at
from app.domains.model import Domain
from app.source_systems.connection_service import _load
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.scan_evaluator import (
    EvaluationPolicy,
    catalog_scan_opt_in,
    connection_domain_id,
    connection_domain_settings,
    evaluate,
)
from app.source_systems.scan_model import (
    DiscoveredContainer,
    ScanDomainRule,
    ScanPolicy,
    ScanScopeRule,
)
from app.source_systems.scan_schemas import (
    NAMESPACE_KINDS,
    ContainerInput,
    ContainerKind,
    Decision,
    DomainRuleInput,
    DomainRuleRead,
    NamespaceKind,
    PolicyInput,
    PolicyRead,
    PreviewRead,
    ScopeRuleInput,
    ScopeRuleRead,
)
from app.users.model import User

ALL_ASSETS = {"include_excluded_assets": True}
# Supported inventory kinds share one validator across every object in a scan.
CONTAINER_KIND = TypeAdapter(ContainerKind)


def assignment_windows(
    db: Session, source_id: int, *, after_id: int = 0
) -> Iterator[list[Asset]]:
    # Disjoint, ordered windows bound preimages while retaining excluded Assets and fresh locked state.
    while assets := list(
        db.scalars(
            select(Asset)
            .where(Asset.source_system_id == source_id, Asset.id > after_id)
            .order_by(Asset.id)
            .limit(500)
            .with_for_update(of=Asset)
            .execution_options(populate_existing=True, **ALL_ASSETS)
        )
    ):
        after_id = assets[-1].id
        yield assets


def policy_settings(
    db: Session,
    record: ScanPolicy | None,
    *,
    compose: bool = True,
    current: bool = False,
    source: SourceSystem | None = None,
    connection_defaults: bool = True,
) -> EvaluationPolicy:
    source = source or (
        db.get(SourceSystem, record.source_system_id) if record else None
    )
    opt_in = source is not None and catalog_scan_opt_in(source.source_type)
    if (
        connection_defaults
        and source is not None
        and (
            domain_id := connection_domain_id(source.source_type, source.data_domain_id)
        )
        is not None
    ):
        # Connection ownership replaces per-catalog mapping; only Domain filters may narrow its scope.
        result = EvaluationPolicy(
            connection_domain_settings(domain_id), catalog_opt_in=True
        )
        if compose:
            from dataclasses import replace

            from app.source_systems.filter_group_service import snapshot

            result = replace(result, delegation=snapshot(db, source))
        return result
    scan_all_catalogs = (
        opt_in
        and source is not None
        and source.connection is not None
        and (source.connection.connection_options_json or {}).get("scan_all_catalogs")
        is True
    )
    if record is None:
        return EvaluationPolicy(
            PolicyInput(), catalog_opt_in=opt_in, scan_all_catalogs=scan_all_catalogs
        )
    # Writers use current reads after taking the source lock, even if authentication opened an older snapshot.
    scope_statement = (
        select(ScanScopeRule)
        .where(ScanScopeRule.policy_id == record.id)
        .order_by(ScanScopeRule.id)
        .execution_options(populate_existing=True)
    )
    domain_statement = (
        select(ScanDomainRule)
        .where(ScanDomainRule.policy_id == record.id)
        .order_by(ScanDomainRule.id)
        .execution_options(populate_existing=True)
    )
    scope = list(
        db.scalars(scope_statement.with_for_update() if current else scope_statement)
    )
    domains = list(
        db.scalars(domain_statement.with_for_update() if current else domain_statement)
    )
    result = EvaluationPolicy(
        PolicyInput(
            catalog_review_enabled=record.catalog_review_enabled,
            default_scan_action=record.default_scan_action,
            unmatched_domain_action=record.unmatched_domain_action,
            scope_rules=[ScopeRuleInput.model_validate(row) for row in scope],
            domain_rules=[DomainRuleInput.model_validate(row) for row in domains],
        ),
        tuple(row.id for row in domains),
        tuple(row.id for row in scope),
        catalog_opt_in=opt_in,
        scan_all_catalogs=scan_all_catalogs,
    )
    if compose:
        from dataclasses import replace

        from app.source_systems.filter_group_service import snapshot

        source = db.get(SourceSystem, record.source_system_id)
        if source is not None:
            result = replace(result, delegation=snapshot(db, source))
    return result


def read_policy(db: Session, record: ScanPolicy) -> PolicyRead:
    # Clients edit only matching rules, never service-managed snapshot attribution.
    evaluation = policy_settings(db, record, connection_defaults=False)
    return PolicyRead(
        id=record.id,
        source_system_id=record.source_system_id,
        version=record.version,
        revision=record.revision,
        status=record.status,
        author_id=record.author_id,
        catalog_review_enabled=record.catalog_review_enabled,
        default_scan_action=record.default_scan_action,
        unmatched_domain_action=record.unmatched_domain_action,
        scope_rules=[
            ScopeRuleRead(**rule.model_dump(), id=identity)
            for rule, identity in zip(
                evaluation.settings.scope_rules, evaluation.scope_rule_ids, strict=True
            )
        ],
        domain_rules=[
            DomainRuleRead(**rule.model_dump(), id=identity)
            for rule, identity in zip(
                evaluation.settings.domain_rules,
                evaluation.domain_rule_ids,
                strict=True,
            )
        ],
        created_at=record.created_at,
        updated_at=record.updated_at,
        published_at=record.published_at,
    )


def get_policy(
    db: Session, source_id: int, policy_id: int, *, for_update: bool = False
) -> ScanPolicy:
    # A valid policy ID from a different connection is never an acceptable reference.
    statement = (
        select(ScanPolicy)
        .where(ScanPolicy.id == policy_id, ScanPolicy.source_system_id == source_id)
        .execution_options(populate_existing=True)
    )
    record = db.scalar(statement.with_for_update() if for_update else statement)
    if record is None:
        raise HTTPException(404, "Scan policy not found")
    return record


def _authority(db: Session, user: User, data: PolicyInput) -> None:
    # Source custody does not itself grant authority to assign another Data Domain.
    for rule in data.domain_rules:
        if rule.domain_id is not None:
            if db.get(Domain, rule.domain_id) is None:
                raise HTTPException(422, "Unknown Data Domain")
            if not authorization.can_manage_catalog_domain(db, user, rule.domain_id):
                raise HTTPException(403, "You cannot assign this Data Domain")


def require_policy_contribution(
    db: Session,
    user: User,
    source: SourceSystem,
    settings: PolicyInput,
    action: CA,
    *,
    subject: CS = CS.SCAN_POLICY,
    private_draft: bool = False,
) -> None:
    if settings.catalog_review_enabled and subject == CS.SCAN_POLICY:
        # Rules-only changes require contribution in both the current and proposed policy domains.
        domains = set(
            db.scalars(
                select(ScanDomainRule.domain_id).where(
                    ScanDomainRule.policy_id == source.active_scan_policy_id
                )
            )
        )
    else:
        # Asset-aware operations also require contribution in retained Asset domains.
        domains = set(
            db.scalars(
                select(Asset.effective_domain_id)
                .where(Asset.source_system_id == source.id)
                .execution_options(include_excluded_assets=True)
            )
        )
    domains.add(source.data_domain_id)
    domains.update(rule.domain_id for rule in settings.domain_rules)
    require_contribution(
        db,
        user,
        authorized=True,
        action=action,
        scopes=[
            ContributionScope(subject, identity)
            for identity in sorted(domains, key=lambda value: value or 0)
        ],
        private_draft=private_draft,
    )


def require_catalog_rule_keys(source: SourceSystem, data: PolicyInput) -> None:
    # Unity Catalog accepts only complete logical mappings; the retired advanced editor cannot be recreated through the API.
    if connection_domain_id(source.source_type, source.data_domain_id) is not None:
        raise HTTPException(
            409,
            "This connection inherits its Data Domain; use Filter Groups instead of catalog mappings",
        )
    if catalog_scan_opt_in(source.source_type) and any(
        rule.logical_key is None for rule in [*data.scope_rules, *data.domain_rules]
    ):
        raise HTTPException(
            422, "Unity Catalog rules must be created through catalog mappings"
        )


def save_draft(
    db: Session,
    user: User,
    source_id: int,
    data: PolicyInput,
    policy_id: int | None = None,
    revision: int | None = None,
    *,
    commit: bool = True,
) -> PolicyRead:
    # Locking the source serializes draft writers with publication and scan enqueueing.
    set_audit_actor(db, user)
    lock_transaction(db.connection(), f"filter-group-configuration:{source_id}")
    source, _ = _load(source_id, db, user, for_update=True)
    require_catalog_rule_keys(source, data)
    # Parent restrictions may target future names, but must belong to this exact platform identity.
    for rule in [*data.scope_rules, *data.domain_rules]:
        if (
            rule.parent_identity is not None
            and rule.parent_identity.partition("://")[2].partition("/")[0]
            != source.code
        ):
            raise HTTPException(422, "Parent scope must belong to this Source System")
    _authority(db, user, data)
    require_policy_contribution(db, user, source, data, CA.EDIT)
    # Every executable source-policy write is conflict-checked under the same source lock.
    from app.source_systems.catalog_conflicts import require_valid, validate_change

    previous = None
    if policy_id is not None:
        existing = get_policy(db, source_id, policy_id, for_update=True)
        if existing.status != "draft" or existing.revision != revision:
            raise HTTPException(409, "Published or stale policy cannot be edited")
        previous = policy_settings(db, existing, compose=False, current=True).settings
    elif source.active_scan_policy_id is not None:
        active = get_policy(db, source_id, source.active_scan_policy_id)
        previous = policy_settings(db, active, compose=False).settings
    require_valid(validate_change(data, previous))
    from app.source_systems.filter_group_service import validate_connections

    validate_connections(db, source, data)
    if previous is not None:
        require_policy_contribution(db, user, source, previous, CA.EDIT)
    if policy_id is None:
        version = (
            db.scalar(
                select(func.max(ScanPolicy.version)).where(
                    ScanPolicy.source_system_id == source_id
                )
            )
            or 0
        ) + 1
        record = ScanPolicy(
            source_system_id=source_id, version=version, author_id=user.id
        )
        db.add(record)
        db.flush()
    else:
        record = get_policy(db, source_id, policy_id, for_update=True)
        if record.status != "draft" or record.revision != revision:
            raise HTTPException(409, "Published or stale policy cannot be edited")
        record.revision += 1
    record.catalog_review_enabled = data.catalog_review_enabled
    record.default_scan_action = data.default_scan_action
    record.unmatched_domain_action = data.unmatched_domain_action
    for rules, model in (
        (data.scope_rules, ScanScopeRule),
        (data.domain_rules, ScanDomainRule),
    ):
        # Preserve row identities for unchanged targets and name/action edits within a logical rule.
        retained = list(
            db.scalars(
                select(model).where(model.policy_id == record.id).with_for_update()
            )
        )
        for rule in rules:
            target = (
                rule.logical_key,
                rule.kind,
                rule.match,
                rule.pattern,
                rule.parent_identity,
            )
            row = next(
                (
                    item
                    for item in retained
                    if (
                        item.logical_key,
                        item.kind,
                        item.match,
                        item.pattern,
                        item.parent_identity,
                    )
                    == target
                ),
                None,
            )
            if row is None:
                db.add(
                    model(
                        policy_id=record.id,
                        source_system_id=source_id,
                        **rule.model_dump(),
                    )
                )
            else:
                retained.remove(row)
                for field, value in rule.model_dump().items():
                    setattr(row, field, value)
        for row in retained:
            db.delete(row)
    db.flush()
    result = read_policy(db, record)
    if commit:
        db.commit()
    return result


def inventory(db: Session, source_id: int) -> list[DiscoveredContainer]:
    # Policy review remains namespace-only even when technical schema inventory is much larger.
    return list(
        db.scalars(
            select(DiscoveredContainer)
            .where(
                DiscoveredContainer.source_system_id == source_id,
                DiscoveredContainer.kind.in_(NAMESPACE_KINDS),
            )
            .order_by(DiscoveredContainer.id)
        )
    )


def chain_for_name(
    source: SourceSystem,
    qualified_name: str | None,
    asset_kind: str | None = None,
    *,
    container_kinds: tuple[NamespaceKind, ...] | None = None,
    registry: connectors.ConnectorRegistry | None = None,
) -> list[ContainerInput]:
    # Connector URIs encode each physical name, avoiding ambiguity from dots or slashes.
    if not qualified_name:
        return []
    # Connector identities use a custom unity_catalog scheme that standard URL parsers reject.
    scheme, separator, remainder = qualified_name.partition("://")
    if not separator:
        return []
    authority, _, path = remainder.partition("/")
    encoded = [part for part in path.split("/") if part]
    # Reuse operation-local profiles without changing URI aliases or the fallback for unknown schemes.
    profile = (
        (
            registry if registry is not None else connectors.create_default_registry()
        ).configuration(scheme)
        if container_kinds is None
        else None
    )
    kinds = (
        container_kinds
        if container_kinds is not None
        else tuple(profile.container_kinds)
        if profile
        else ("database",)
    )
    if scheme == "odbc":
        # ODBC locators distinguish missing schema levels from actual names with kind segments.
        indices: list[tuple[int, Literal["database", "schema", "table"]]] = [
            (0, "database")
        ]
        if len(encoded) > 2 and encoded[1] == "schema":
            indices.append((2, "schema"))
        relation_index = indices[-1][0] + 2
        if asset_kind in {"table", "view", "column"} and len(encoded) > relation_index:
            indices.append((relation_index, "table"))
        chain: list[ContainerInput] = []
        for index, kind in indices:
            if index >= len(encoded):
                break
            chain.append(
                ContainerInput(
                    kind=kind,
                    name=unquote(encoded[index]),
                    canonical_identity=f"{scheme}://{authority}/"
                    + "/".join(encoded[: index + 1]),
                    parent_identity=chain[-1].canonical_identity if chain else None,
                )
            )
        return chain
    if asset_kind in {"catalog", "database", "schema"}:
        depth = kinds.index(asset_kind) + 1 if asset_kind in kinds else len(kinds)
    else:
        depth = min(len(encoded), len(kinds))
    result: list[ContainerInput] = []
    for index, (name, kind) in enumerate(zip(encoded[:depth], kinds, strict=False)):
        identity = f"{scheme}://{authority}/" + "/".join(encoded[: index + 1])
        result.append(
            ContainerInput(
                kind=kind,
                name=unquote(name),
                canonical_identity=identity,
                parent_identity=result[-1].canonical_identity if result else None,
            )
        )
    # Delegated table exclusions also govern views and columns through their table-name ancestor.
    if asset_kind in {"table", "view", "column"} and len(encoded) > len(kinds):
        table_depth = len(kinds)
        identity = f"{scheme}://{authority}/" + "/".join(encoded[: table_depth + 1])
        result.append(
            ContainerInput(
                kind="table",
                name=unquote(encoded[table_depth]),
                canonical_identity=identity,
                parent_identity=result[-1].canonical_identity if result else None,
            )
        )
    return result


def resolve_asset(
    asset: Asset,
    decision: Decision,
    policy_id: int | None,
    container_id: int | None = None,
) -> bool:
    # Manual lifecycle choices are independent of both scan scope and Data Domain resolution.
    previous = (asset.effective_data_domain_id, asset.resolved_domain_kind)
    explicit = asset.data_domain_id is not None or asset.assignment_mode in {
        "enterprise_shared",
        "unassigned",
    }
    if asset.data_domain_id is not None:
        asset.assignment_mode = "explicit"
        asset.effective_data_domain_id, asset.resolved_domain_kind = (
            asset.data_domain_id,
            "domain",
        )
    elif explicit:
        asset.effective_data_domain_id, asset.resolved_domain_kind = (
            None,
            asset.assignment_mode,
        )
    else:
        asset.assignment_mode = "inherited"
        asset.effective_data_domain_id, asset.resolved_domain_kind = (
            decision.domain_id,
            decision.domain_kind,
        )
    asset.assignment_origin = (
        "explicit"
        if explicit
        else (
            "group_rule"
            if decision.inherited_domain_suspended
            else (
                "rule"
                if decision.domain_rule_id
                else (
                    "policy_default"
                    if decision.domain_kind == "unassigned" and policy_id is not None
                    else "source_default"
                )
            )
        )
    )
    asset.filter_group_id = decision.filter_group_id
    asset.filter_group_policy_id = decision.group_policy_id
    asset.filter_group_rule_index = None if explicit else decision.group_rule_index
    asset.assignment_policy_id = policy_id
    asset.assignment_rule_id = None if explicit else decision.domain_rule_id
    asset.assignment_resolved_at = _utcnow()
    asset.scan_eligible = decision.eligible
    if container_id is not None:
        asset.discovery_container_id = container_id
    return previous != (asset.effective_data_domain_id, asset.resolved_domain_kind)


def resolve_scope_assets(
    db: Session, decisions: list[tuple[Asset, Decision]], policy_id: int | None
) -> None:
    # A scope-only update never changes observation timestamps or explicit ownership.
    excluded = [
        (asset, decision, asset.updated_at)
        for asset, decision in decisions
        if not decision.eligible
    ]
    if excluded:
        with preserve_updated_at(db):
            for asset, decision, _ in excluded:
                inherited = (
                    asset.data_domain_id is None
                    and asset.assignment_mode == "inherited"
                )
                suspended = (
                    asset.assignment_origin == "group_rule"
                    and asset.resolved_domain_kind == "unassigned"
                )
                if inherited and decision.inherited_domain_suspended != suspended:
                    # Resume inheritance even if a separate ordinary exclusion still applies.
                    resolve_asset(asset, decision, policy_id)
                else:
                    asset.scan_eligible = False
                    asset.filter_group_id = decision.filter_group_id
                    asset.filter_group_policy_id = decision.group_policy_id
                    asset.filter_group_rule_index = (
                        None
                        if asset.data_domain_id is not None
                        or asset.assignment_mode in {"enterprise_shared", "unassigned"}
                        else decision.group_rule_index
                    )
                if db.is_modified(asset, include_collections=False):
                    # Preserve the ORM onupdate value as well as the database-trigger timestamp.
                    flag_modified(asset, "updated_at")
            db.flush()
        for asset, _, timestamp in excluded:
            set_committed_value(asset, "updated_at", timestamp)
    for asset, decision in decisions:
        if decision.eligible:
            resolve_asset(asset, decision, policy_id)


def preview(db: Session, source: SourceSystem, record: ScanPolicy) -> PreviewRead:
    # Catalog publication binds rules and inventory only; other policy workflows also review retained Assets.
    evaluation = policy_settings(db, record)
    containers = inventory(db, source.id)
    assets = (
        []
        if record.catalog_review_enabled
        else list(
            db.scalars(
                select(Asset)
                .where(Asset.source_system_id == source.id)
                .order_by(Asset.id)
                .execution_options(populate_existing=True, **ALL_ASSETS)
            )
        )
    )
    fingerprint = [
        read_policy(db, record).model_dump_json(),
        str(source.data_domain_id),
        str(source.updated_at),
        evaluation.delegation.model_dump_json() if evaluation.delegation else "",
    ]
    registry = connectors.create_default_registry()
    decisions = [
        evaluate(
            evaluation,
            chain_for_name(source, c.qualified_name, c.kind, registry=registry),
            source.data_domain_id,
        )
        for c in containers
    ]
    fingerprint.extend(
        f"{c.id}:{c.qualified_name}:{c.discovery_run_id}:{c.last_seen_at}:{c.enumeration_complete}"
        for c in containers
    )
    from app.source_systems.scan_review import describe_asset_impact

    active = (
        db.get(ScanPolicy, source.active_scan_policy_id)
        if assets and source.active_scan_policy_id
        else None
    )
    current = policy_settings(db, active, source=source) if assets else evaluation
    excluded = changes = exceptions = leaving = 0
    for asset in assets:
        chain = chain_for_name(
            source,
            asset.external_qualified_name,
            asset.asset_type.code,
            registry=registry,
        )
        decision = evaluate(
            evaluation,
            chain,
            source.data_domain_id,
        )
        excluded += not decision.eligible
        leaving += asset.scan_eligible and not decision.eligible
        exceptions += (
            describe_asset_impact(
                asset,
                decision,
                evaluate(
                    current,
                    chain,
                    source.data_domain_id,
                ),
            ).ownership_exception
            is not None
        )
        if asset.data_domain_id is None and asset.assignment_mode == "inherited":
            changes += (asset.effective_data_domain_id, asset.resolved_domain_kind) != (
                decision.domain_id,
                decision.domain_kind,
            )
        fingerprint.append(
            f"{asset.id}:{asset.updated_at}:{asset.data_domain_id}:{asset.assignment_mode}:{asset.scan_eligible}:{asset.effective_data_domain_id}:{asset.resolved_domain_kind}:{asset.description}:{asset.status}:{asset.last_seen_at}:{asset.external_qualified_name}:{asset.asset_type_id}:{asset.name}:{asset.data_owner_id}:{asset.data_owner_since}"
        )
    from app.source_systems.scan_review import container_decisions

    review = container_decisions(db, source, record)
    from app.source_systems.catalog_conflicts import conflicts
    from app.source_systems.filter_group_service import connection_conflicts

    return PreviewRead(
        validation=conflicts(evaluation.settings)
        + connection_conflicts(db, source, evaluation.settings),
        policy=read_policy(db, record),
        summary=review.summary,
        domain_summary=review.domain_summary,
        leaving_assets=None if record.catalog_review_enabled else leaving,
        token=sha256("\n".join(fingerprint).encode()).hexdigest(),
        containers=len(containers),
        eligible=sum(d.eligible for d in decisions),
        conflicts=sum(d.conflict for d in decisions),
        existing_assets=None if record.catalog_review_enabled else len(assets),
        excluded_assets=None if record.catalog_review_enabled else excluded,
        domain_changes=None if record.catalog_review_enabled else changes,
        ownership_exceptions=None if record.catalog_review_enabled else exceptions,
    )


def _publish(
    db: Session,
    user: User,
    source_id: int,
    policy_id: int,
    token: str,
    launch_scan: bool,
) -> PolicyRead:
    # The worker uses this same source row lock when claiming; queued snapshots remain pinned.
    set_audit_actor(db, user)
    source, _ = _load(source_id, db, user, for_update=True)
    record = get_policy(db, source_id, policy_id, for_update=True)
    require_catalog_rule_keys(source, PolicyInput())
    require_policy_contribution(
        db, user, source, policy_settings(db, record).settings, CA.PUBLISH
    )
    from app.source_systems.catalog_session_model import CatalogMutationReceipt

    receipt_key = sha256(f"catalog-publication:{token}".encode()).hexdigest()
    receipt_hash = sha256(f"{token}:{launch_scan}".encode()).hexdigest()
    if record.catalog_review_enabled:
        # A lost publication response must not enqueue a second scan or republish the policy.
        receipt = db.scalar(
            select(CatalogMutationReceipt).where(
                CatalogMutationReceipt.source_system_id == source_id,
                CatalogMutationReceipt.policy_id == policy_id,
                CatalogMutationReceipt.user_id == user.id,
                CatalogMutationReceipt.request_id == receipt_key,
            )
        )
        if receipt is not None:
            if receipt.request_hash != receipt_hash:
                raise HTTPException(409, "Retry the original publication action")
            return PolicyRead.model_validate(receipt.response)
    if db.scalar(
        select(SourceSystemSyncRun.id).where(
            SourceSystemSyncRun.source_system_id == source_id,
            SourceSystemSyncRun.status.in_(("queued", "running")),
        )
    ):
        raise HTTPException(
            409, "Finish queued or running source jobs before publication"
        )
    if record.status != "draft":
        raise HTTPException(409, "Published policies are immutable")
    evaluation = policy_settings(db, record, current=True)
    from app.source_systems.catalog_conflicts import conflicts, require_valid

    require_valid(conflicts(evaluation.settings))
    _authority(db, user, evaluation.settings)
    from app.source_systems.filter_group_service import validate_connections

    validate_connections(db, source, evaluation.settings)
    if not record.catalog_review_enabled:
        # Asset-aware workflows lock retained metadata before checking the reviewed impact.
        for _ in db.scalars(
            select(Asset.id)
            .where(Asset.source_system_id == source_id)
            .order_by(Asset.id)
            .with_for_update(of=Asset)
            .execution_options(yield_per=500, **ALL_ASSETS)
        ):
            pass
    if preview(db, source, record).token != token:
        raise HTTPException(409, "Preview is stale; preview the policy again")
    if not record.catalog_review_enabled:
        registry = connectors.create_default_registry()
        for assets in assignment_windows(db, source_id):
            stage_existing_many(db, assets)
            decisions = []
            for asset in assets:
                decision = evaluate(
                    evaluation,
                    chain_for_name(
                        source,
                        asset.external_qualified_name,
                        asset.asset_type.code,
                        registry=registry,
                    ),
                    source.data_domain_id,
                )
                decisions.append((asset, decision))
            resolve_scope_assets(db, decisions, record.id)
            db.flush()
            finalize_history_unit(
                db, asset_ids=[asset.id for asset in assets], seal_source_id=source_id
            )
    record.status, record.published_at = "published", _utcnow()
    # Publish the snapshot before the Source System pointer is allowed to reference it.
    db.flush()
    source.active_scan_policy_id = record.id
    db.flush()
    from app.source_systems.scan_logging import emit_scan, scan_identity

    queued = None
    if launch_scan:
        from app.source_systems.jobs import enqueue_source_sync

        queued = scan_identity(enqueue_source_sync(source, db))
    result = read_policy(db, record)
    if record.catalog_review_enabled:
        db.add(
            CatalogMutationReceipt(
                source_system_id=source_id,
                policy_id=policy_id,
                user_id=user.id,
                request_id=receipt_key,
                request_hash=receipt_hash,
                response=result.model_dump(mode="json"),
            )
        )
    finalize_history_unit(db)
    db.commit()
    if queued is not None:
        emit_scan("scan.queued", status="queued", **queued)
    return result


def publish(
    db: Session,
    user: User,
    source_id: int,
    policy_id: int,
    token: str,
    launch_scan: bool,
) -> PolicyRead:
    # The connection lock also fences workers whose heartbeat expired while remote I/O continued.
    from app.source_systems.execution_lock import source_execution_lock

    lock_transaction(db.connection(), f"filter-group-configuration:{source_id}")
    _load(source_id, db, user, for_update=True)
    with source_execution_lock(db, source_id):
        return _publish(db, user, source_id, policy_id, token, launch_scan)


def discard_draft(
    db: Session, user: User, source_id: int, policy_id: int, revision: int
) -> None:
    # Source-level serialization prevents discarding a draft that another editor just published.
    set_audit_actor(db, user)
    source, _ = _load(source_id, db, user, for_update=True)
    record = get_policy(db, source_id, policy_id, for_update=True)
    if record.status != "draft" or record.revision != revision:
        raise HTTPException(409, "Published or stale policy cannot be discarded")
    require_policy_contribution(
        db, user, source, policy_settings(db, record).settings, CA.DISCARD_DRAFT
    )
    # Remove draft rules with audit attribution; published history and the active pointer remain intact.
    for model in (ScanScopeRule, ScanDomainRule):
        for rule in db.scalars(select(model).where(model.policy_id == policy_id)):
            db.delete(rule)
    db.flush()
    db.delete(record)
    db.commit()


def _inventory_lookup(
    db: Session,
    source_id: int,
    identifier: int | str | None,
    *,
    by_asset: bool,
) -> DiscoveredContainer | None:
    # Resolve each exact container reference once per Unity application transaction.
    if identifier is None:
        return None
    batch = current_batch(db, source_id)
    key = (by_asset, identifier)
    if batch is not None and key in batch.container_lookups:
        return batch.container_lookups[key]
    container = db.scalar(
        select(DiscoveredContainer).where(
            DiscoveredContainer.source_system_id == source_id,
            DiscoveredContainer.imported_asset_id == identifier
            if by_asset
            else DiscoveredContainer.canonical_identity == identifier,
        )
    )
    if batch is not None and len(batch.container_lookups) < MAX_KEYS:
        batch.container_lookups[key] = container
    return container


def _remember_inventory(
    db: Session,
    source_id: int,
    container: DiscoveredContainer,
    previous_identity: str,
    previous_asset_id: int | None,
) -> None:
    # Renames and new bindings replace earlier references before subsequent children resolve their parents.
    batch = current_batch(db, source_id)
    if batch is None:
        return
    for by_asset, previous, current_identity in (
        (False, previous_identity, container.canonical_identity),
        (True, previous_asset_id, container.imported_asset_id),
    ):
        if previous is not None and previous != current_identity:
            key = (by_asset, previous)
            if batch.container_lookups.get(key) is container:
                batch.container_lookups.pop(key)
    for by_asset, identifier in (
        (False, container.canonical_identity),
        (True, container.imported_asset_id),
    ):
        if identifier is not None:
            key = (by_asset, identifier)
            if (
                key in batch.container_lookups
                or len(batch.container_lookups) < MAX_KEYS
            ):
                batch.container_lookups[key] = container


def upsert_discovered_container(
    db: Session,
    source_id: int,
    run_id: int,
    observed_at: datetime,
    item: DiscoveredAsset,
    chain: list[ContainerInput],
    *,
    asset: Asset | None = None,
    parent: Asset | None = None,
) -> DiscoveredContainer:
    # Imported schema inventory follows the reconciler's actual identity, including provider generations.
    kind = CONTAINER_KIND.validate_python(item.asset_type_code)
    identity = (
        asset.external_id or item.external_qualified_name
        if asset is not None and kind not in NAMESPACE_KINDS
        else item.external_qualified_name
    )
    from app.unity_catalog.sync.application import current

    application = current(db)
    container = (
        (
            application.imported.get(asset.id)
            if asset is not None
            else application.inventory.get(identity)
        )
        if application is not None
        else _inventory_lookup(
            db,
            source_id,
            asset.id if asset is not None else identity,
            by_asset=asset is not None,
        )
    )
    if container is None and asset is not None:
        container = (
            application.inventory.get(identity)
            if application is not None
            else _inventory_lookup(db, source_id, identity, by_asset=False)
        )
    parent_identity = (
        chain[-1].parent_identity
        if chain
        and (
            kind in NAMESPACE_KINDS
            or chain[-1].kind == "table"
            and kind in {"table", "view"}
        )
        else chain[-1].canonical_identity
        if chain
        else None
    )
    parent_container = (
        (
            application.imported.get(parent.id)
            if parent is not None
            else application.inventory.get(parent_identity)
            if parent_identity is not None
            else None
        )
        if application is not None
        else _inventory_lookup(
            db,
            source_id,
            parent.id if parent is not None else parent_identity,
            by_asset=parent is not None,
        )
        if parent is not None or parent_identity is not None
        else None
    )
    if kind == "column" and (
        parent_container is None
        or parent_container.kind not in {"table", "view"}
        or parent_container.discovery_run_id != run_id
    ):
        raise ConnectorDiscoveryError()
    if container is None:
        container = DiscoveredContainer(
            source_system_id=source_id,
            kind=kind,
            name=item.name,
            canonical_identity=identity,
            qualified_name=item.external_qualified_name,
            external_id=item.external_id,
            first_seen_at=observed_at,
            last_seen_at=observed_at,
        )
        db.add(container)
    previous_identity = container.canonical_identity
    previous_asset_id = container.imported_asset_id
    container.kind = kind
    container.name = item.name
    container.canonical_identity = identity
    container.qualified_name = item.external_qualified_name
    container.external_id = asset.external_id if asset is not None else item.external_id
    container.parent_id = parent_container.id if parent_container else None
    if asset is not None:
        container.imported_asset_id = asset.id
    container.last_seen_at = observed_at
    container.discovery_run_id = run_id
    container.enumeration_complete = False
    container.diagnostics = None
    if application is not None:
        # Keep the complete inventory maps coherent through renames and newly allocated parent links.
        if (
            previous_identity != identity
            and application.inventory.get(previous_identity) is container
        ):
            application.inventory.pop(previous_identity)
        application.inventory[identity] = container
        if asset is not None:
            application.imported[asset.id] = container
        if container.id is None and not (
            kind == "column" and application.defer_column_writes
        ):
            # Namespace IDs are needed by children; leaf columns can share their fenced receipt flush.
            db.flush()
    else:
        db.flush()
        _remember_inventory(
            db, source_id, container, previous_identity, previous_asset_id
        )
    return container
