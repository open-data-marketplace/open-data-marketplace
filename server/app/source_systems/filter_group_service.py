"""Rule-connected delegation, explicit editors and optional exclusion publication."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import connectors
from app.assets.history_service import finalize_history_unit, stage_existing_many
from app.assets.model import Asset
from app.assets.service import _utcnow
from app.audit.service import set_audit_actor
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import ContributionScope, require_contribution
from app.core.database.locks import lock_transaction
from app.domains.model import Domain
from app.source_systems.access import can_manage_source_system
from app.source_systems.filter_group_model import (
    FilterGroup,
    FilterGroupMember,
    FilterGroupPolicy,
)
from app.source_systems.filter_group_schemas import (
    Capabilities,
    DelegationSnapshot,
    FilterGroupDecision,
    FilterGroupPage,
    FilterGroupPolicyRead,
    GroupDraftInput,
    GroupInput,
    GroupMemberDomain,
    GroupMemberOptions,
    GroupMemberRead,
    GroupMembersInput,
    GroupPreview,
    GroupRead,
    GroupSaveInput,
    GroupSnapshot,
    GroupSourceRule,
    GroupUpdate,
)
from app.source_systems.model import SourceSystem
from app.source_systems.scan_evaluator import (
    EvaluationPolicy,
    catalog_scan_opt_in,
    connection_domain_id,
    connection_domain_settings,
    evaluate,
    matches,
)
from app.source_systems.scan_model import DiscoveredContainer, ScanPolicy
from app.source_systems.scan_schemas import (
    AssetImpactPage,
    CatalogConflict,
    CatalogConflictRule,
    ContainerInput,
    FilterGroupPolicyInput,
    GroupFilterInput,
    PolicyInput,
)
from app.users.model import User


def source_for(
    db: Session, user: User, source_id: int, *, lock: bool = False
) -> SourceSystem:
    # All entry points enforce enabled human access, including direct service callers.
    if user.is_disabled:
        raise HTTPException(403, "Disabled account")
    # Group configuration must not wait for a scanner's Source System row lock.
    query = (
        select(SourceSystem)
        .where(SourceSystem.id == source_id)
        .execution_options(populate_existing=True)
    )
    source = db.scalar(query)
    if source is None:
        raise HTTPException(404, "Source System not found")
    return source


def source_rules(db: Session, source: SourceSystem) -> list[GroupSourceRule]:
    # Only published logical catalog inclusions can authorize a connected group.
    from app.source_systems.scan_service import policy_settings

    if (
        domain_id := connection_domain_id(source.source_type, source.data_domain_id)
    ) is not None:
        # Direct ownership needs neither discovered catalogs nor a published Mapping group.
        domain = db.get_one(Domain, domain_id)
        existing = db.scalar(
            select(FilterGroup.id).where(
                FilterGroup.source_system_id == source.id,
                FilterGroup.domain_id == domain_id,
                FilterGroup.deleted_at.is_(None),
            )
        )
        return [
            GroupSourceRule(
                key=str(domain_id),
                name=domain.name,
                rules=connection_domain_settings(domain_id).scope_rules,
                domain_kind="domain",
                domain_id=domain_id,
                domain_name=domain.name,
                connected_group_id=existing,
            )
        ]
    record = (
        db.get(ScanPolicy, source.active_scan_policy_id)
        if source.active_scan_policy_id
        else None
    )
    if record is None or record.status != "published":
        return []
    settings = policy_settings(db, record, compose=False).settings
    if catalog_scan_opt_in(source.source_type):
        return domain_scopes(db, source, settings)
    domains = dict(db.execute(select(Domain.id, Domain.name)).all())
    connected = dict(
        db.execute(
            select(FilterGroup.source_rule_key, FilterGroup.id).where(
                FilterGroup.source_system_id == source.id,
                FilterGroup.deleted_at.is_(None),
            )
        ).all()
    )
    result = []
    for key in dict.fromkeys(
        rule.logical_key
        for rule in settings.scope_rules
        if rule.logical_key
        and rule.enabled
        and rule.kind == "catalog"
        and rule.action == "include"
    ):
        rules = [
            rule
            for rule in settings.scope_rules
            if rule.logical_key == key and rule.enabled and rule.action == "include"
        ]
        assignment = next(
            (
                rule
                for rule in settings.domain_rules
                if rule.logical_key == key and rule.enabled
            ),
            None,
        )
        if assignment is None:
            continue
        result.append(
            GroupSourceRule(
                key=key,
                name=rules[0].name,
                rules=rules,
                domain_kind=assignment.action,
                domain_id=assignment.domain_id,
                domain_name=domains.get(
                    assignment.domain_id, f"Data Domain {assignment.domain_id}"
                )
                if assignment.domain_id
                else assignment.action.replace("_", " ").capitalize(),
                connected_group_id=connected.get(key),
            )
        )
    return result


def domain_scopes(
    db: Session, source: SourceSystem, settings: PolicyInput
) -> list[GroupSourceRule]:
    # Offer only Data Domains with discovered catalogs admitted by published mappings.
    policy = EvaluationPolicy(settings, catalog_opt_in=True)
    assigned: set[int] = set()
    for container in db.scalars(
        select(DiscoveredContainer).where(
            DiscoveredContainer.source_system_id == source.id,
            DiscoveredContainer.kind == "catalog",
        )
    ):
        decision = evaluate(
            policy,
            [
                ContainerInput(
                    kind="catalog",
                    name=container.name,
                    canonical_identity=container.canonical_identity,
                )
            ],
            source.data_domain_id,
        )
        if (
            decision.eligible
            and decision.domain_kind == "domain"
            and decision.domain_id is not None
        ):
            assigned.add(decision.domain_id)
    connected = dict(
        db.execute(
            select(FilterGroup.domain_id, FilterGroup.id).where(
                FilterGroup.source_system_id == source.id,
                FilterGroup.deleted_at.is_(None),
            )
        ).all()
    )
    result = []
    for domain in db.scalars(
        select(Domain).where(Domain.id.in_(assigned)).order_by(Domain.name)
    ):
        # Aggregate every mapping to this exact Domain; subdomains retain independent filters.
        keys = {
            rule.logical_key
            for rule in settings.domain_rules
            if rule.enabled and rule.action == "domain" and rule.domain_id == domain.id
        }
        rules = [
            rule
            for rule in settings.scope_rules
            if rule.enabled and rule.action == "include" and rule.logical_key in keys
        ]
        result.append(
            GroupSourceRule(
                key=str(domain.id),
                name=domain.name,
                rules=rules,
                domain_kind="domain",
                domain_id=domain.id,
                domain_name=domain.name,
                connected_group_id=connected.get(domain.id),
            )
        )
    return result


def scope_key(group: FilterGroup | GroupInput) -> str | None:
    # Domain identity is independent of mapping rule names, grouping and publication versions.
    return (
        str(group.domain_id) if group.domain_id is not None else group.source_rule_key
    )


def is_member(db: Session, user: User, group: FilterGroup) -> bool:
    # Membership is resolved live; Application Domain responsibilities confer no implicit authority.
    return (
        group.deleted_at is None
        and not user.is_disabled
        and db.scalar(
            select(FilterGroupMember.id).where(
                FilterGroupMember.group_id == group.id,
                FilterGroupMember.user_id == user.id,
            )
        )
        is not None
    )


def can_edit_source_system_filter_rules(
    db: Session, user: User, source: SourceSystem, group: FilterGroup
) -> bool:
    # Delegates may narrow only an active group that still has its published inclusion.
    admin = can_manage_source_system(db, user, source) and not user.is_disabled
    connected = any(rule.key == scope_key(group) for rule in source_rules(db, source))
    return (admin or is_member(db, user, group)) and group.active and connected


def capabilities(
    db: Session, user: User, source: SourceSystem, group: FilterGroup
) -> Capabilities:
    # Share the operation decision between the workspace and every checked group write.
    admin = can_manage_source_system(db, user, source) and not user.is_disabled
    editor = can_edit_source_system_filter_rules(db, user, source, group)
    return Capabilities(
        administer=admin,
        edit_policy=editor,
        publish_policy=editor,
        reason="Editors may only narrow the connected source inclusion; missing or disabled source rules suspend this group",
    )


def can_read_source_system_filter_groups(
    db: Session, user: User, source: SourceSystem | None = None
) -> bool:
    # Unrelated source registrations and group identifiers remain private.
    from app.authorization.policy import is_admin

    if user.is_disabled:
        return False
    if is_admin(user):
        return True
    query = (
        select(FilterGroupMember.id)
        .join(FilterGroup, FilterGroup.id == FilterGroupMember.group_id)
        .where(
            FilterGroupMember.user_id == user.id,
            FilterGroup.deleted_at.is_(None),
        )
    )
    if source is not None:
        query = query.where(FilterGroupMember.source_system_id == source.id)
        if connection_domain_id(source.source_type, source.data_domain_id) is not None:
            query = query.where(FilterGroup.domain_id == source.data_domain_id)
    return db.scalar(query.limit(1)) is not None


def group_for(
    db: Session,
    user: User,
    source_id: int,
    group_id: int,
    *,
    edit: bool = False,
    admin: bool = False,
) -> tuple[SourceSystem, FilterGroup]:
    # Every lookup checks both the source identity and the current explicit editor list.
    source = source_for(db, user, source_id)
    group = db.scalar(
        select(FilterGroup)
        .where(
            FilterGroup.id == group_id,
            FilterGroup.source_system_id == source_id,
            FilterGroup.deleted_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )
    if (
        group is not None
        and connection_domain_id(source.source_type, source.data_domain_id) is not None
        and group.domain_id != source.data_domain_id
    ):
        raise HTTPException(404, "Filter Group not found")
    if group is None or not (
        can_manage_source_system(db, user, source) or is_member(db, user, group)
    ):
        raise HTTPException(404, "Filter Group not found")
    caps = capabilities(db, user, source, group)
    if admin and not caps.administer or edit and not caps.edit_policy:
        raise HTTPException(
            403,
            "This operation requires administrator or active group editor authority",
        )
    return source, group


def member_domains(
    db: Session, user_ids: list[int]
) -> dict[int, list[GroupMemberDomain]]:
    # Show direct stewardship, engineering and ownership context without inventing domain membership.
    from app.application_domains.model import ApplicationDomain
    from app.application_domains.responsibility import (
        UserApplicationDomainResponsibility,
    )
    from app.users.domain_responsibility import UserDomainResponsibility

    contexts: dict[int, dict[tuple[str, int], GroupMemberDomain]] = {
        identity: {} for identity in user_ids
    }
    if not user_ids:
        return {}
    data = list(
        db.execute(
            select(UserDomainResponsibility.user_id, Domain.id, Domain.name)
            .join(Domain, Domain.id == UserDomainResponsibility.domain_id)
            .where(UserDomainResponsibility.user_id.in_(user_ids))
        )
    )
    data.extend(
        db.execute(
            select(Domain.functional_owner_id, Domain.id, Domain.name).where(
                Domain.functional_owner_id.in_(user_ids)
            )
        )
    )
    applications = list(
        db.execute(
            select(
                UserApplicationDomainResponsibility.user_id,
                ApplicationDomain.id,
                ApplicationDomain.name,
            )
            .join(
                ApplicationDomain,
                ApplicationDomain.id
                == UserApplicationDomainResponsibility.application_domain_id,
            )
            .where(UserApplicationDomainResponsibility.user_id.in_(user_ids))
        )
    )
    applications.extend(
        db.execute(
            select(
                ApplicationDomain.application_domain_owner_id,
                ApplicationDomain.id,
                ApplicationDomain.name,
            ).where(ApplicationDomain.application_domain_owner_id.in_(user_ids))
        )
    )
    for identity, domain_id, name in data:
        contexts[identity][("data", domain_id)] = GroupMemberDomain(
            id=domain_id, name=name, kind="data"
        )
    for identity, domain_id, name in applications:
        contexts[identity][("application", domain_id)] = GroupMemberDomain(
            id=domain_id, name=name, kind="application"
        )
    return {
        identity: sorted(
            values.values(),
            key=lambda domain: (domain.kind != "data", domain.name.casefold()),
        )
        for identity, values in contexts.items()
    }


def member_options(
    db: Session, user: User, source_id: int, group_id: int, search: str, limit: int
) -> GroupMemberOptions:
    # Directory search stays administrator-only, enabled-account-only and bounded on the server.
    from app.users.service import search_user_owner_options

    group_for(db, user, source_id, group_id, admin=True)
    page = search_user_owner_options(db, search=search, limit=limit, active=True)
    domains = member_domains(db, [person.id for person in page.items])
    return GroupMemberOptions(
        items=[
            GroupMemberRead(
                user_id=person.id,
                name=person.display_name,
                is_disabled=False,
                domains=domains.get(person.id, []),
            )
            for person in page.items
        ],
        total=page.total,
    )


def read_group(
    db: Session, user: User, source: SourceSystem, group: FilterGroup
) -> GroupRead:
    # Inherited scope is current inventory matching the parent, including future catalogs once discovered.
    from app.source_systems.scan_service import inventory

    parent = next(
        (rule for rule in source_rules(db, source) if rule.key == scope_key(group)),
        None,
    )
    caps = capabilities(db, user, source, group)
    # Membership identities and responsibility labels belong only to the administrator workspace.
    members = (
        [
            GroupMemberRead(
                user_id=person.id,
                name=" ".join(
                    part for part in (person.firstname, person.lastname) if part
                )
                or person.username,
                is_disabled=person.is_disabled,
            )
            for person in db.scalars(
                select(User)
                .join(FilterGroupMember, FilterGroupMember.user_id == User.id)
                .where(FilterGroupMember.group_id == group.id)
                .order_by(User.username)
            )
        ]
        if caps.administer
        else []
    )
    domains = member_domains(db, [member.user_id for member in members])
    for member in members:
        member.domains = domains.get(member.user_id, [])
    count = (
        sum(
            container.kind == "catalog"
            and any(
                matches(
                    rule,
                    ContainerInput(
                        kind="catalog",
                        name=container.name,
                        canonical_identity=container.canonical_identity,
                    ),
                )
                for rule in parent.rules
            )
            for container in inventory(db, source.id)
        )
        if parent
        else 0
    )
    # Domain renames are reflected immediately without maintaining a second display name.
    fields = GroupInput.model_validate(group, from_attributes=True).model_dump()
    if group.domain_id is not None:
        fields["name"] = db.get_one(Domain, group.domain_id).name
    return GroupRead(
        **fields,
        id=group.id,
        source_system_id=source.id,
        revision=group.revision,
        active_policy_id=group.active_policy_id,
        author_id=group.author_id,
        created_at=group.created_at,
        updated_at=group.updated_at,
        source_rule=parent,
        members=members,
        scope_count=count,
        published_version=db.get_one(FilterGroupPolicy, group.active_policy_id).version
        if group.active_policy_id
        else None,
        capabilities=caps,
    )


@contextmanager
def mutation(
    db: Session,
    user: User,
    source_id: int,
    *,
    group_id: int | None = None,
    reconcile_assets: bool = False,
) -> Iterator[SourceSystem]:
    # Serialize configuration changes, including creation, independently of long-running source execution.
    source_for(db, user, source_id)
    lock_transaction(db.connection(), f"filter-group-configuration:{source_id}")
    source = source_for(db, user, source_id)
    if group_id is not None:
        # Share the group-row lock with immediate filter saves before rechecking revisions and authority.
        db.execute(
            select(FilterGroup.id)
            .where(
                FilterGroup.id == group_id,
                FilterGroup.source_system_id == source_id,
            )
            .with_for_update()
        )
    set_audit_actor(db, user)
    yield source
    if reconcile_assets:
        reconcile(db, source)
    finalize_history_unit(db)
    db.commit()


def snapshot(
    db: Session,
    source: SourceSystem,
    override: FilterGroupPolicy | None = None,
    *,
    lock: bool = False,
) -> DelegationSnapshot:
    # Workers pin a parent logical identity plus immutable optional filters, never live editor permissions.
    statement = (
        select(FilterGroup)
        .where(
            FilterGroup.source_system_id == source.id,
            FilterGroup.deleted_at.is_(None),
        )
        .order_by(FilterGroup.id)
    )
    if connection_domain_id(source.source_type, source.data_domain_id) is not None:
        statement = statement.where(FilterGroup.domain_id == source.data_domain_id)
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    groups = []
    for group in db.scalars(statement):
        record = (
            override
            if override is not None and override.group_id == group.id
            else db.get(
                FilterGroupPolicy,
                group.active_policy_id,
                populate_existing=lock,
                with_for_update=lock,
            )
            if group.active_policy_id
            else None
        )
        groups.append(
            GroupSnapshot(
                group_id=group.id,
                active=group.active,
                revision=group.revision,
                source_rule_key=group.source_rule_key,
                domain_id=group.domain_id,
                policy_id=record.id if record else None,
                settings=FilterGroupPolicyInput.model_validate(record.settings)
                if record
                else None,
            )
        )
    return DelegationSnapshot(
        connection_domain_owned=connection_domain_id(
            source.source_type, source.data_domain_id
        )
        is not None,
        source_policy_id=source.active_scan_policy_id,
        source_domain_id=source.data_domain_id,
        groups=groups,
    )


def connection_conflicts(
    db: Session, source: SourceSystem, settings: PolicyInput
) -> list[CatalogConflict]:
    # Reject even potential future overlap: two active groups may never compete for a catalog.
    from app.source_systems.catalog_conflicts import overlap

    if catalog_scan_opt_in(source.source_type):
        # Catalog mapping validation owns overlap checks; one group per Domain prevents competing filters.
        return []
    groups = list(
        db.scalars(
            select(FilterGroup).where(
                FilterGroup.source_system_id == source.id,
                FilterGroup.active.is_(True),
                FilterGroup.deleted_at.is_(None),
            )
        )
    )
    issues: list[CatalogConflict] = []
    for index, left in enumerate(groups):
        for right in groups[index + 1 :]:
            a = [
                rule
                for rule in settings.scope_rules
                if rule.enabled
                and rule.action == "include"
                and rule.logical_key == left.source_rule_key
            ]
            b = [
                rule
                for rule in settings.scope_rules
                if rule.enabled
                and rule.action == "include"
                and rule.logical_key == right.source_rule_key
            ]
            for first in a:
                for second in b:
                    shared = overlap(
                        first.match, first.pattern, second.match, second.pattern
                    )
                    if shared.overlaps is False:
                        continue
                    # Group ownership is part of the effective outcome even when destinations are identical.
                    refs = []
                    for scope, group in ((first, left), (second, right)):
                        assignment = next(
                            (
                                rule
                                for rule in settings.domain_rules
                                if rule.enabled
                                and rule.logical_key == group.source_rule_key
                                and (rule.match, rule.pattern)
                                == (scope.match, scope.pattern)
                            ),
                            None,
                        )
                        refs.append(
                            CatalogConflictRule(
                                name=scope.name,
                                expression=scope.pattern,
                                match=scope.match,
                                domain_kind=assignment.action
                                if assignment
                                else "unassigned",
                                domain_id=assignment.domain_id if assignment else None,
                                filter_group_name=group.name,
                            )
                        )
                    issues.append(
                        CatalogConflict(
                            code="uncertain_group_overlap"
                            if shared.overlaps is None
                            else "delegated_group_conflict",
                            message="Cannot verify overlap between these Filter Group scopes. Use exact names or simpler, disjoint patterns."
                            if shared.overlaps is None
                            else "These rules make the applicable Filter Group ambiguous. Choose disjoint group scopes, even when their Data Domain is the same.",
                            rules=refs,
                            possible_name=shared.witness,
                        )
                    )
                    if len(issues) >= 100:
                        return issues
    return issues


def validate_connections(
    db: Session, source: SourceSystem, settings: PolicyInput
) -> None:
    # Group creation, source writes and publication use the same structured conflict contract.
    from app.source_systems.catalog_conflicts import require_valid
    from app.source_systems.scan_service import policy_settings

    if catalog_scan_opt_in(source.source_type):
        # Mapping changes freely move catalogs between Domain scopes without reconnecting groups.
        return
    require_valid(connection_conflicts(db, source, settings))
    active = (
        db.get(ScanPolicy, source.active_scan_policy_id)
        if source.active_scan_policy_id
        else None
    )
    previous = policy_settings(db, active, compose=False).settings
    for name, key in db.execute(
        select(FilterGroup.name, FilterGroup.source_rule_key).where(
            FilterGroup.source_system_id == source.id,
            FilterGroup.deleted_at.is_(None),
        )
    ):
        # A stable key cannot silently grant a team different scope or assignments through a generic API.
        before = sorted(
            rule.model_dump_json(exclude={"name"})
            for rule in [*previous.scope_rules, *previous.domain_rules]
            if rule.logical_key == key
        )
        after = sorted(
            rule.model_dump_json(exclude={"name"})
            for rule in [*settings.scope_rules, *settings.domain_rules]
            if rule.logical_key == key
        )
        if before != after:
            raise HTTPException(
                409,
                f'The inclusion connected to Filter Group "{name}" cannot change. '
                "Reconnect or remove the Filter Group before changing its scope or Data Domain.",
            )


def require_group_contribution(
    db: Session, user: User, source: SourceSystem, group: FilterGroup, action: CA
) -> None:
    # Feature restrictions apply only to the inherited destination, never to unrelated source domains.
    parent = next(
        (rule for rule in source_rules(db, source) if rule.key == scope_key(group)),
        None,
    )
    if parent is None:
        raise HTTPException(
            409, "The connected source inclusion is no longer published"
        )
    require_contribution(
        db,
        user,
        authorized=True,
        action=action,
        scopes=[ContributionScope(CS.SCAN_POLICY, parent.domain_id)],
    )


def evaluation(
    db: Session, source: SourceSystem, override: FilterGroupPolicy | None = None
) -> EvaluationPolicy:
    # The same composed evaluator powers group preview, reconciliation and worker execution.
    from app.source_systems.scan_service import policy_settings

    record = (
        db.get(ScanPolicy, source.active_scan_policy_id)
        if source.active_scan_policy_id
        else None
    )
    return replace(
        policy_settings(db, record, compose=False, source=source),
        delegation=snapshot(db, source, override),
    )


def _filter_rule_versions(
    policy: EvaluationPolicy | None,
) -> dict[tuple[int | None, int | None], str]:
    # Match identity includes the saved filter content, not just its position in a policy.
    return (
        {
            (group.group_id, index): rule.model_dump_json()
            for group in policy.delegation.groups
            if group.settings is not None
            for index, rule in enumerate(group.settings.scope_rules)
        }
        if policy is not None and policy.delegation is not None
        else {}
    )


def reconcile(
    db: Session,
    source: SourceSystem,
    previous_policy: EvaluationPolicy | None = None,
) -> None:
    # ORM updates preserve identity/history/explicit overrides; search reads eligibility and domains from these rows.
    from app.source_systems.scan_service import (
        assignment_windows,
        chain_for_name,
        resolve_scope_assets,
    )

    policy = evaluation(db, source)
    previous_rules = _filter_rule_versions(previous_policy)
    current_rules = _filter_rule_versions(policy)
    registry = connectors.create_default_registry()
    for assets in assignment_windows(db, source.id):
        decisions = []
        for asset in assets:
            chain = chain_for_name(
                source,
                asset.external_qualified_name,
                asset.asset_type.code,
                registry=registry,
            )
            decision = evaluate(
                policy,
                chain,
                source.data_domain_id,
            )
            if previous_policy is not None:
                # Filter-only edits retain the last effective provenance of unchanged Assets.
                previous = evaluate(previous_policy, chain, source.data_domain_id)
                previous_key = (previous.filter_group_id, previous.group_rule_index)
                current_key = (decision.filter_group_id, decision.group_rule_index)
                if (
                    asset.scan_eligible == previous.eligible == decision.eligible
                    and previous_key == current_key
                    and previous_rules.get(previous_key)
                    == current_rules.get(current_key)
                ):
                    continue
            decisions.append((asset, decision))
        if not decisions:
            continue
        stage_existing_many(db, [asset for asset, _ in decisions])
        resolve_scope_assets(db, decisions, source.active_scan_policy_id)
        db.flush()
        finalize_history_unit(
            db, asset_ids=[asset.id for asset, _ in decisions], seal_source_id=source.id
        )


def manage_group(
    db: Session,
    user: User,
    source_id: int,
    data: GroupInput,
    group_id: int | None = None,
) -> GroupRead:
    # Only an administrator may connect or change the source rule which establishes delegated authority.
    if not can_manage_source_system(db, user, source_for(db, user, source_id)):
        raise HTTPException(403, "Source System administration required")
    # New groups have no filters; retain Asset provenance until a scan or policy change reconciles it.
    with mutation(
        db,
        user,
        source_id,
        group_id=group_id,
        reconcile_assets=group_id is not None,
    ) as source:
        if catalog_scan_opt_in(source.source_type):
            if (
                source.data_domain_id is not None
                and data.domain_id != source.data_domain_id
            ):
                raise HTTPException(422, "Choose the connection's Data Domain")
            if data.domain_id is None or data.source_rule_key is not None:
                raise HTTPException(
                    422, "Choose a Data Domain for this Unity Catalog connection"
                )
        elif data.source_rule_key is None or data.domain_id is not None:
            raise HTTPException(
                422, "Choose a published source inclusion for this connector"
            )
        # Unity Catalog group names always follow the selected Domain, including API callers.
        if data.domain_id is not None:
            domain = db.get(Domain, data.domain_id)
            if domain is None:
                raise HTTPException(422, "Choose an existing Data Domain")
            data = data.model_copy(update={"name": domain.name})
        elif data.name is None:
            raise HTTPException(422, "Enter a Filter Group name")
        previous = db.get(FilterGroup, group_id) if group_id is not None else None
        connected = any(
            rule.key == scope_key(data) for rule in source_rules(db, source)
        )
        if not connected and (
            data.active or previous is None or scope_key(previous) != scope_key(data)
        ):
            raise HTTPException(
                422,
                "Choose a Data Domain with included catalogs"
                if catalog_scan_opt_in(source.source_type)
                else "Choose an enabled published source-level catalog inclusion rule",
            )
        if db.scalar(
            select(FilterGroup.id).where(
                FilterGroup.source_system_id == source_id,
                FilterGroup.deleted_at.is_(None),
                FilterGroup.id != (group_id or 0),
                ((FilterGroup.name == data.name) & FilterGroup.domain_id.is_(None))
                | (
                    (FilterGroup.domain_id == data.domain_id)
                    if data.domain_id is not None
                    else (FilterGroup.source_rule_key == data.source_rule_key)
                ),
            )
        ):
            raise HTTPException(
                409, "This name or Data Domain already has a Filter Group"
            )
        if group_id is None:
            group = FilterGroup(
                source_system_id=source_id, author_id=user.id, **data.model_dump()
            )
            db.add(group)
        else:
            _, group = group_for(db, user, source_id, group_id, admin=True)
            if not isinstance(data, GroupUpdate) or data.revision != group.revision:
                raise HTTPException(409, "Filter Group revision is stale")
            for key, value in data.model_dump(exclude={"revision"}).items():
                setattr(group, key, value)
            group.revision += 1
        db.flush()
        validate_connections(db, source, evaluation(db, source).settings)
        result = read_group(db, user, source, group)
    return result


def ensure_connection_group(db: Session, user: User, source_id: int) -> GroupRead:
    # Opening direct-domain filters creates their single group idempotently, without granting new editors.
    source = source_for(db, user, source_id)
    if connection_domain_id(source.source_type, source.data_domain_id) is None:
        raise HTTPException(
            422, "This Unity Catalog connection has no assigned Data Domain"
        )
    existing = db.scalar(
        select(FilterGroup.id).where(
            FilterGroup.source_system_id == source_id,
            FilterGroup.domain_id == source.data_domain_id,
            FilterGroup.deleted_at.is_(None),
        )
    )
    if existing is not None:
        _, group = group_for(db, user, source_id, existing)
        return read_group(db, user, source, group)
    if not can_manage_source_system(db, user, source):
        raise HTTPException(403, "Source System administration required")
    with mutation(db, user, source_id) as source:
        domain_id = connection_domain_id(source.source_type, source.data_domain_id)
        if domain_id is None:
            raise HTTPException(409, "The connection's Data Domain changed; refresh")
        group = db.scalar(
            select(FilterGroup).where(
                FilterGroup.source_system_id == source_id,
                FilterGroup.domain_id == domain_id,
                FilterGroup.deleted_at.is_(None),
            )
        )
        if group is None:
            group = FilterGroup(
                source_system_id=source_id,
                domain_id=domain_id,
                name=db.get_one(Domain, domain_id).name,
                author_id=user.id,
                active=True,
            )
            db.add(group)
            db.flush()
        result = read_group(db, user, source, group)
    return result


def delete_group(
    db: Session, user: User, source_id: int, group_id: int, revision: int
) -> None:
    # Administrators retire delegation; source rules and immutable policy history remain authoritative.
    source, _ = group_for(db, user, source_id, group_id, admin=True)
    if connection_domain_id(source.source_type, source.data_domain_id) is not None:
        raise HTTPException(
            409,
            "The connection's Filter Group is managed automatically; disable its additional filters instead",
        )
    with mutation(db, user, source_id, group_id=group_id, reconcile_assets=True):
        _, group = group_for(db, user, source_id, group_id, admin=True)
        if group.revision != revision:
            raise HTTPException(
                409, "Filter Group revision is stale; refresh before deleting"
            )
        group.deleted_at = _utcnow()
        group.active = False
        group.revision += 1
        # Revoke editor access in the same transaction as removing the group from future scans.
        for member in db.scalars(
            select(FilterGroupMember).where(FilterGroupMember.group_id == group_id)
        ):
            db.delete(member)
        db.flush()


def set_members(
    db: Session, user: User, source_id: int, group_id: int, data: GroupMembersInput
) -> GroupRead:
    # Explicit members may edit filters but cannot add editors or configure the shared connection.
    group_for(db, user, source_id, group_id, admin=True)
    with mutation(db, user, source_id, group_id=group_id) as source:
        _, group = group_for(db, user, source_id, group_id, admin=True)
        if data.revision != group.revision:
            raise HTTPException(409, "Filter Group revision is stale")
        people = list(
            db.scalars(
                select(User).where(
                    User.id.in_(data.user_ids), User.is_disabled.is_(False)
                )
            )
        )
        if len(people) != len(data.user_ids):
            raise HTTPException(422, "Choose enabled existing users")
        existing = list(
            db.scalars(
                select(FilterGroupMember).where(FilterGroupMember.group_id == group_id)
            )
        )
        for member in existing:
            if member.user_id not in data.user_ids:
                db.delete(member)
        known = {member.user_id for member in existing}
        for identity in data.user_ids:
            if identity not in known:
                db.add(
                    FilterGroupMember(
                        source_system_id=source_id,
                        group_id=group_id,
                        user_id=identity,
                        author_id=user.id,
                    )
                )
        group.revision += 1
        db.flush()
        result = read_group(db, user, source, group)
    return result


def policy_for(
    db: Session, source_id: int, group_id: int, policy_id: int, user: User
) -> FilterGroupPolicy:
    # Every history and mutation lookup is constrained by both owning identifiers.
    source, group = group_for(db, user, source_id, group_id)
    row = db.scalar(
        select(FilterGroupPolicy)
        .where(
            FilterGroupPolicy.id == policy_id,
            FilterGroupPolicy.source_system_id == source_id,
            FilterGroupPolicy.group_id == group_id,
        )
        .execution_options(populate_existing=True)
    )
    if row is None or (
        not can_manage_source_system(db, user, source)
        and row.id != group.active_policy_id
        and not (row.status == "draft" and row.author_id == user.id)
    ):
        raise HTTPException(404, "Group policy not found")
    return row


def validate_settings(
    db: Session,
    source: SourceSystem,
    group: FilterGroup,
    data: FilterGroupPolicyInput | PolicyInput,
) -> None:
    # Empty filters inherit source inclusion and assignment; filters may only narrow that result.
    from app.source_systems.catalog_conflicts import overlap
    from app.source_systems.scan_service import chain_for_name

    if (
        data.domain_rules
        or data.default_scan_action != "include"
        or data.unmatched_domain_action != "source_default"
        or data.catalog_review_enabled
    ):
        raise HTTPException(
            422,
            "Group policies only contain additional exclusions; scope and assignment are inherited",
        )
    parent = next(
        (rule for rule in source_rules(db, source) if rule.key == scope_key(group)),
        None,
    )
    if parent is None:
        raise HTTPException(
            409, "The connected source inclusion is no longer published"
        )
    supported = supported_filter_targets(source)
    for rule in data.scope_rules:
        if rule.action != "exclude" or rule.kind not in supported:
            raise HTTPException(
                422, "This connector does not support the selected exclusion target"
            )
        if (
            isinstance(rule, GroupFilterInput)
            and rule.suspend_inherited_domain
            and (not catalog_scan_opt_in(source.source_type) or rule.kind != "schema")
        ):
            raise HTTPException(
                422,
                "Only Unity Catalog Schema exclusions can suspend an inherited Data Domain",
            )
        # Reject impossible catalog filters without requiring future catalogs to be discovered already.
        # Broad or analytically uncertain expressions remain clipped to the inherited scope at runtime.
        if rule.kind == "catalog" and all(
            overlap(rule.match, rule.pattern, target.match, target.pattern).overlaps
            is False
            for target in parent.rules
        ):
            expressions = ", ".join(target.pattern for target in parent.rules)
            raise HTTPException(
                422,
                f'Catalog expression "{rule.pattern}" cannot match this group\'s '
                f"inherited catalog scope ({expressions}). Choose an expression "
                "that matches catalogs within this scope.",
            )
        if rule.parent_identity:
            chain = chain_for_name(
                source,
                rule.parent_identity,
                "schema" if rule.kind == "table" else "catalog",
            )
            if (
                not chain
                or chain[-1].canonical_identity != rule.parent_identity
                or rule.parent_identity.partition("://")[2].partition("/")[0]
                != source.code
                or not any(matches(target, chain[0]) for target in parent.rules)
            ):
                raise HTTPException(
                    403, "Filter parent must be a catalog in the connected inclusion"
                )
            if rule.kind == "catalog":
                raise HTTPException(422, "Catalog filters do not have a parent catalog")
            expected_parents = (
                {"database", "schema"} if rule.kind == "table" else {"catalog"}
            )
            if chain[-1].kind not in expected_parents:
                raise HTTPException(
                    422, "Choose the exact immediate parent namespace for this filter"
                )


def require_suspension_authority(
    db: Session,
    user: User,
    source: SourceSystem,
    group: FilterGroup,
    settings: FilterGroupPolicyInput,
) -> None:
    # Delegates may change ordinary filters, but only administrators can change ownership suspension.
    if can_manage_source_system(db, user, source):
        return
    active = (
        db.get(FilterGroupPolicy, group.active_policy_id)
        if group.active_policy_id
        else None
    )
    previous = (
        FilterGroupPolicyInput.model_validate(active.settings)
        if active
        else FilterGroupPolicyInput()
    )
    if [rule for rule in previous.scope_rules if rule.suspend_inherited_domain] != [
        rule for rule in settings.scope_rules if rule.suspend_inherited_domain
    ]:
        raise HTTPException(
            403,
            "Only administrators can change exclusions that suspend an inherited Data Domain",
        )


def save_filters(
    db: Session, user: User, source_id: int, group_id: int, data: GroupSaveInput
) -> FilterGroupPolicyRead:
    # Filter activation is atomic but deliberately does not wait for source execution.
    group_for(db, user, source_id, group_id, edit=True)
    # All groups reconcile shared Assets, so serialize configuration snapshots without taking the execution fence.
    lock_transaction(db.connection(), f"filter-group-configuration:{source_id}")
    db.execute(
        select(FilterGroup.id)
        .where(
            FilterGroup.id == group_id,
            FilterGroup.source_system_id == source_id,
        )
        .with_for_update()
    )
    source, group = group_for(db, user, source_id, group_id, edit=True)
    if (group.revision, group.active_policy_id) != (
        data.group_revision,
        data.active_policy_id,
    ):
        raise HTTPException(
            409, "Filters or group permissions changed; reload before saving"
        )
    validate_settings(db, source, group, data.settings)
    require_suspension_authority(db, user, source, group, data.settings)
    require_group_contribution(db, user, source, group, CA.EDIT)
    require_group_contribution(db, user, source, group, CA.PUBLISH)
    previous_policy = evaluation(db, source)
    # Retain immutable saved versions for audit and pinned scans, without creating editable policy rows.
    set_audit_actor(db, user)
    version = (
        db.scalar(
            select(func.max(FilterGroupPolicy.version)).where(
                FilterGroupPolicy.group_id == group_id
            )
        )
        or 0
    ) + 1
    row = FilterGroupPolicy(
        source_system_id=source_id,
        group_id=group_id,
        version=version,
        group_revision=group.revision,
        author_id=user.id,
        settings=data.settings.model_dump(mode="json"),
        status="published",
        published_at=_utcnow(),
    )
    db.add(row)
    db.flush()
    group.active_policy_id = row.id
    group.revision += 1
    db.flush()
    result = FilterGroupPolicyRead.model_validate(row)
    # Running scans stop at their next fenced boundary when this configuration revision changes.
    reconcile(db, source, previous_policy)
    finalize_history_unit(db)
    db.commit()
    return result


def save_policy(
    db: Session,
    user: User,
    source_id: int,
    group_id: int,
    data: GroupDraftInput,
    policy_id: int | None = None,
) -> FilterGroupPolicyRead:
    # Whole-filter-set replacement is atomic and acknowledges the current group and membership revision.
    group_for(db, user, source_id, group_id, edit=True)
    with mutation(db, user, source_id, group_id=group_id) as source:
        _, group = group_for(db, user, source_id, group_id, edit=True)
        validate_settings(db, source, group, data.settings)
        settings = FilterGroupPolicyInput.model_validate(data.settings)
        require_suspension_authority(db, user, source, group, settings)
        require_group_contribution(db, user, source, group, CA.EDIT)
        if policy_id is None:
            version = (
                db.scalar(
                    select(func.max(FilterGroupPolicy.version)).where(
                        FilterGroupPolicy.group_id == group_id
                    )
                )
                or 0
            ) + 1
            row = FilterGroupPolicy(
                source_system_id=source_id,
                group_id=group_id,
                version=version,
                group_revision=group.revision,
                author_id=user.id,
                settings=settings.model_dump(mode="json"),
            )
            db.add(row)
        else:
            row = policy_for(db, source_id, group_id, policy_id, user)
            if row.status != "draft" or row.revision != data.revision:
                raise HTTPException(409, "Published or stale draft cannot be edited")
            row.settings, row.group_revision = (
                settings.model_dump(mode="json"),
                group.revision,
            )
            row.revision += 1
        db.flush()
        result = FilterGroupPolicyRead.model_validate(row)
    return result


def decisions(
    db: Session,
    user: User,
    source_id: int,
    group_id: int,
    policy_id: int | None,
    offset: int,
    limit: int,
    search: str = "",
    status: str = "",
    parent_identity: str | None = None,
    context: bool = False,
) -> FilterGroupPage:
    # A group without a policy still exposes its inherited source scope; reads never create drafts.
    from app.source_systems.scan_service import chain_for_name, inventory

    source, group = group_for(db, user, source_id, group_id)
    row = policy_for(db, source_id, group_id, policy_id, user) if policy_id else None
    policy = evaluation(db, source, row)
    caps = capabilities(db, user, source, group)
    all_rows = inventory(db, source_id)
    resolved = [
        (container, chain_for_name(source, container.qualified_name, container.kind))
        for container in all_rows
    ]
    evaluated = [
        (container, chain, evaluate(policy, chain, source.data_domain_id))
        for container, chain in resolved
        if chain
    ]
    visible = [
        (container, chain, decision)
        for container, chain, decision in evaluated
        if decision.filter_group_id == group_id or context and caps.administer
    ]
    visible_ids = {container.canonical_identity for container, _, _ in visible}
    results = []
    for container, chain, decision in visible:
        # Unclaimed source defaults remain pending review, matching the platform policy's inventory view.
        if (
            decision.filter_group_id is None
            and policy.settings.default_scan_action == "exclude"
            and not any(
                matches(rule, node)
                for node in chain
                for rule in policy.settings.scope_rules
            )
        ):
            decision.pending = True
            decision.explanation.append(
                "Excluded by source default; pending an explicit scan inclusion"
            )
        state = (
            "conflicting"
            if decision.conflict
            else "pending"
            if decision.pending
            else "included"
            if decision.eligible
            else "excluded"
        )
        if (
            search.casefold() not in container.name.casefold()
            or status
            and state != status
        ):
            continue
        parent = chain[-1].parent_identity
        if (
            parent_identity == "__root__"
            and parent in visible_ids
            or parent_identity not in (None, "__root__")
            and parent != parent_identity
        ):
            continue
        owned = decision.filter_group_id == group_id
        editable = owned and caps.edit_policy and not decision.platform_locked
        settings = FilterGroupPolicyInput.model_validate(row.settings) if row else None
        if settings is None and group.active_policy_id:
            settings = FilterGroupPolicyInput.model_validate(
                db.get_one(FilterGroupPolicy, group.active_policy_id).settings
            )
        origin = (
            "group_rule" if decision.group_rule_index is not None else "inherited_rule"
        )
        results.append(
            FilterGroupDecision(
                container=chain[-1],
                container_id=container.id,
                children_count=sum(
                    child.parent_id == container.id
                    and child.canonical_identity in visible_ids
                    for child in all_rows
                ),
                state=state,
                decision=decision,
                editable=editable,
                access="platform_locked"
                if decision.platform_locked
                else "editable"
                if editable
                else "read_only",
                assignment_source=origin,
                reason="Outside this group's delegated scope"
                if not owned
                else "Platform exclusion or delegation hold"
                if decision.platform_locked
                else "Editable within the connected source inclusion"
                if editable
                else "Read-only group policy",
            )
        )
    return FilterGroupPage(items=results[offset : offset + limit], total=len(results))


def preview(
    db: Session, user: User, source_id: int, group_id: int, policy_id: int
) -> GroupPreview:
    # Token covers all groups, platform rules, inventory and retained Assets, not just this draft.
    from app.source_systems.scan_service import chain_for_name, inventory, read_policy

    source, _ = group_for(db, user, source_id, group_id)
    row = policy_for(db, source_id, group_id, policy_id, user)
    policy = evaluation(db, source, row)
    assert policy.delegation is not None
    fingerprint = [
        policy.delegation.model_dump_json(),
        str(source.updated_at),
        str(row.revision),
        str(row.group_revision),
    ]
    if source.active_scan_policy_id:
        active = db.get(ScanPolicy, source.active_scan_policy_id)
        assert active is not None
        fingerprint.append(read_policy(db, active).model_dump_json())
    counts = dict(
        included=0,
        excluded=0,
        pending=0,
        conflicts=0,
        domain_changes=0,
        ownership_exceptions=0,
        leaving_scope=0,
        new_eligible_containers=0,
    )
    from app.source_systems.scan_review import describe_asset_impact

    current = evaluation(db, source)
    for container in inventory(db, source_id):
        fingerprint.append(
            f"{container.id}:{container.updated_at}:{container.enumeration_complete}"
        )
        decision = evaluate(
            policy,
            chain_for_name(source, container.qualified_name, container.kind),
            source.data_domain_id,
        )
        if decision.filter_group_id == group_id:
            key = (
                "conflicts"
                if decision.conflict
                else "pending"
                if decision.pending
                else "included"
                if decision.eligible
                else "excluded"
            )
            counts[key] += 1
            old = evaluate(
                current,
                chain_for_name(source, container.qualified_name, container.kind),
                source.data_domain_id,
            )
            counts["new_eligible_containers"] += decision.eligible and not old.eligible
    for asset in db.scalars(
        select(Asset)
        .where(Asset.source_system_id == source_id)
        .order_by(Asset.id)
        .execution_options(populate_existing=True, include_excluded_assets=True)
    ):
        fingerprint.append(
            f"{asset.id}:{asset.updated_at}:{asset.scan_eligible}:{asset.effective_data_domain_id}:{asset.resolved_domain_kind}:{asset.data_domain_id}:{asset.assignment_mode}:{asset.data_owner_id}:{asset.data_owner_since}"
        )
        decision = evaluate(
            policy,
            chain_for_name(
                source, asset.external_qualified_name, asset.asset_type.code
            ),
            source.data_domain_id,
        )
        if decision.filter_group_id == group_id:
            counts["leaving_scope"] += bool(
                asset.scan_eligible and not decision.eligible
            )
            counts["ownership_exceptions"] += bool(
                describe_asset_impact(
                    asset,
                    decision,
                    evaluate(
                        current,
                        chain_for_name(
                            source, asset.external_qualified_name, asset.asset_type.code
                        ),
                        source.data_domain_id,
                    ),
                ).ownership_exception
            )
            counts["domain_changes"] += bool(
                asset.data_domain_id is None
                and asset.assignment_mode == "inherited"
                and (asset.effective_data_domain_id, asset.resolved_domain_kind)
                != (decision.domain_id, decision.domain_kind)
            )
    return GroupPreview(
        policy=FilterGroupPolicyRead.model_validate(row),
        token=sha256("\n".join(fingerprint).encode()).hexdigest(),
        **counts,
    )


def publish(
    db: Session, user: User, source_id: int, group_id: int, policy_id: int, token: str
) -> FilterGroupPolicyRead:
    # Publication is self-service within a live source inclusion; changed group membership reject the draft.
    group_for(db, user, source_id, group_id, edit=True)
    with mutation(
        db, user, source_id, group_id=group_id, reconcile_assets=True
    ) as source:
        _, group = group_for(db, user, source_id, group_id, edit=True)
        row = policy_for(db, source_id, group_id, policy_id, user)
        if (
            not group.active
            or row.status != "draft"
            or row.group_revision != group.revision
        ):
            raise HTTPException(
                409,
                "Group is disabled, policy published, or group changed; refresh the draft",
            )
        settings = FilterGroupPolicyInput.model_validate(row.settings)
        validate_settings(db, source, group, settings)
        require_suspension_authority(db, user, source, group, settings)
        # Row locks prevent concurrent Asset edits from changing impact after token validation.
        for _ in db.scalars(
            select(Asset.id)
            .where(Asset.source_system_id == source_id)
            .order_by(Asset.id)
            .with_for_update(of=Asset)
            .execution_options(yield_per=500, include_excluded_assets=True)
        ):
            pass
        review = preview(db, user, source_id, group_id, policy_id)
        if review.token != token:
            raise HTTPException(409, "Preview is stale; refresh before publication")
        if review.conflicts:
            raise HTTPException(
                409, "Resolve conflicting group mappings before publication"
            )
        require_group_contribution(db, user, source, group, CA.PUBLISH)
        row.status, row.published_at = "published", _utcnow()
        db.flush()
        group.active_policy_id = row.id
        group.revision += 1
        db.flush()
        result = FilterGroupPolicyRead.model_validate(row)
    return result


def impacts(
    db: Session,
    user: User,
    source_id: int,
    group_id: int,
    policy_id: int,
    category: str,
    offset: int,
    limit: int,
) -> AssetImpactPage:
    # List retained Asset changes only for this team's effective scope, preserving explicit overrides.
    from app.source_systems.scan_review import (
        describe_asset_impact,
        populate_impact_owners,
    )
    from app.source_systems.scan_service import chain_for_name

    source, _ = group_for(db, user, source_id, group_id)
    policy = evaluation(
        db, source, policy_for(db, source_id, group_id, policy_id, user)
    )
    current = evaluation(db, source)
    changed = []
    for asset in db.scalars(
        select(Asset)
        .where(Asset.source_system_id == source_id)
        .order_by(Asset.id)
        .execution_options(include_excluded_assets=True)
    ):
        decision = evaluate(
            policy,
            chain_for_name(
                source, asset.external_qualified_name, asset.asset_type.code
            ),
            source.data_domain_id,
        )
        if decision.filter_group_id != group_id:
            continue
        inherited = (
            asset.data_domain_id is None and asset.assignment_mode == "inherited"
        )
        domain_changed = inherited and (
            asset.effective_data_domain_id,
            asset.resolved_domain_kind,
        ) != (decision.domain_id, decision.domain_kind)
        leaving = asset.scan_eligible and not decision.eligible
        impact = describe_asset_impact(
            asset,
            decision,
            evaluate(
                current,
                chain_for_name(
                    source, asset.external_qualified_name, asset.asset_type.code
                ),
                source.data_domain_id,
            ),
        )
        if (
            category == "ownership_exceptions"
            and not impact.ownership_exception
            or category == "domain_changes"
            and not domain_changed
            or category == "leaving_scope"
            and not leaving
        ):
            continue
        changed.append(impact)
    page = changed[offset : offset + limit]
    populate_impact_owners(page, db)
    return AssetImpactPage(items=page, total=len(changed))


def supported_filter_targets(source: SourceSystem) -> set[str]:
    # Offer namespace targets only when the configured connector supplies them; table scans share the evaluator.
    from app.connectors import create_default_registry

    profile = create_default_registry().configuration(source.source_type)
    return (
        (
            set(profile.container_kinds)
            | ({"table"} if profile.dataset_type == "table" else set())
        )
        if profile
        else set()
    )
