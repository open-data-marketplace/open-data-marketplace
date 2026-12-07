"""Bounded current-state evidence for disabled ownership and stewardship assignments."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal, TypeGuard

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.authorization.principal import AgentPrincipal, Principal
from app.data_management_maturity import service as maturity_service
from app.domains.model import Domain
from app.mcp import service as mcp_service
from app.source_systems.model import SourceSystem
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

MAX_EVALUATED_RECORDS = 5000
MAX_EVALUATED_OWNERSHIP_NODES = 25000
MAX_OWNERSHIP_DEPTH = 100
MAX_PAGE_SIZE = 50
MAX_EVIDENCE_PER_ITEM = 10
DEFAULT_MINIMUM_AFFECTED_ASSETS = 2
DEFAULT_MINIMUM_AFFECTED_ASSIGNMENTS = 2


class ContinuityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=25, ge=1, le=MAX_PAGE_SIZE)
    offset: int = Field(default=0, ge=0, le=10000)


class DataSourcesWithDisabledOwnersInput(ContinuityInput):
    minimum_affected_assets: int = Field(
        default=DEFAULT_MINIMUM_AFFECTED_ASSETS,
        ge=1,
        le=MAX_EVALUATED_RECORDS,
    )
    source_system_id: int | None = Field(default=None, gt=0, le=2**31 - 1)
    data_domain_id: int | None = Field(default=None, gt=0, le=2**31 - 1)


class DataDomainsWithDisabledStewardsInput(ContinuityInput):
    minimum_affected_role_assignments: int = Field(
        default=DEFAULT_MINIMUM_AFFECTED_ASSIGNMENTS,
        ge=1,
        le=MAX_EVALUATED_RECORDS,
    )
    data_domain_id: int | None = Field(default=None, gt=0, le=2**31 - 1)


class OwnershipEvidence(BaseModel):
    asset_id: int
    asset_name: str
    asset_url: str
    owner_id: int
    owner_name: str
    owner_status: Literal["disabled"]
    ownership_type: Literal["direct", "inherited"]
    owner_assignment_asset_id: int
    owner_assignment_asset_name: str


class DataSourceContinuityItem(BaseModel):
    source_system_id: int
    source_system_name: str
    source_system_url: str
    source_system_is_active: bool
    total_linked_active_assets: int
    assets_with_disabled_owners: int
    percentage_assets_with_disabled_owners: Decimal
    distinct_disabled_owners: int
    distinct_enabled_owners: int
    unowned_assets: int
    owner_status_unavailable_assets: int
    assets_with_inactive_owners: int | None = None
    distinct_inactive_owners: int | None = None
    evidence: list[OwnershipEvidence]
    evidence_truncated: bool
    recommendation: str


class StewardshipEvidence(BaseModel):
    assignment_id: int
    user_id: int
    user_name: str
    user_status: Literal["disabled"]
    role: Literal["steward", "lead_data_steward"]
    role_label: Literal["Data Steward", "Lead Data Steward"]


class DataDomainContinuityItem(BaseModel):
    data_domain_id: int
    data_domain_name: str
    data_domain_url: str
    total_data_steward_assignments: int
    total_lead_data_steward_assignments: int
    disabled_data_steward_assignments: int
    disabled_lead_data_steward_assignments: int
    enabled_data_steward_assignments: int
    enabled_lead_data_steward_assignments: int
    affected_people: int
    affected_role_assignments: int
    has_enabled_lead_data_steward: bool
    has_enabled_data_steward_or_lead: bool
    inactive_data_steward_assignments: int | None = None
    inactive_lead_data_steward_assignments: int | None = None
    evidence: list[StewardshipEvidence]
    evidence_truncated: bool
    recommendation: str


class ContinuityMetadata(BaseModel):
    threshold_used: int
    filters_applied: dict[str, int | None]
    statuses_counted: list[Literal["disabled"]]
    unsupported_statuses: list[Literal["inactive"]]
    inactive_status_supported: bool = False
    deduplication_basis: str
    total: int
    limit: int
    offset: int
    returned: int
    has_more: bool
    evidence_limit_per_item: int = MAX_EVIDENCE_PER_ITEM
    generated_at: datetime


class DataSourcesWithDisabledOwnersResponse(BaseModel):
    items: list[DataSourceContinuityItem]
    metadata: ContinuityMetadata
    limitations: list[str]


class DataDomainsWithDisabledStewardsResponse(BaseModel):
    items: list[DataDomainContinuityItem]
    metadata: ContinuityMetadata
    limitations: list[str]


@dataclass(frozen=True)
class _OwnerAssignment:
    asset_id: int
    owner_assignment_asset_id: int
    owner_id: int


def _is_steward_role(
    role: str,
) -> TypeGuard[Literal["steward", "lead_data_steward"]]:
    return role in {"steward", "lead_data_steward"}


def _authorize(actor: Principal) -> None:
    """Keep organization-wide continuity reporting behind existing enterprise access."""
    maturity_service.authorize_evaluation(actor)
    if (
        isinstance(actor, AgentPrincipal)
        and "data_management_maturity:enterprise_read" not in actor.permissions
    ):
        raise HTTPException(
            403, "An explicit enterprise Data Management insight grant is required"
        )


def _display_name(user: User) -> str:
    return (
        user.display_name
        or " ".join(part for part in (user.firstname, user.lastname) if part)
        or user.username
    )


def _effective_owners(
    db: Session, assets: list[Asset]
) -> tuple[dict[int, list[_OwnerAssignment]], dict[int, User], dict[int, str]]:
    """Resolve nearest direct-or-inherited owners in batched containment queries."""
    roots = {asset.id for asset in assets}
    frontier_by_root = {identity: {identity} for identity in roots}
    visited_by_root = {identity: {identity} for identity in roots}
    resolved: dict[int, list[_OwnerAssignment]] = {}
    asset_names = {asset.id: asset.display_name or asset.name for asset in assets}
    examined_nodes = len(roots)

    for _depth in range(MAX_OWNERSHIP_DEPTH + 1):
        if not frontier_by_root:
            break
        candidate_ids = set().union(*frontier_by_root.values())
        candidate_rows = db.execute(
            select(Asset.id, Asset.data_owner_id, Asset.name, Asset.display_name).where(
                Asset.id.in_(candidate_ids)
            )
        ).all()
        candidate_by_id = {row.id: row for row in candidate_rows}
        asset_names.update(
            {row.id: row.display_name or row.name for row in candidate_rows}
        )

        unresolved: dict[int, set[int]] = {}
        for root, frontier in frontier_by_root.items():
            assignments = [
                _OwnerAssignment(
                    asset_id=root,
                    owner_assignment_asset_id=identity,
                    owner_id=candidate_by_id[identity].data_owner_id,
                )
                for identity in frontier
                if identity in candidate_by_id
                and candidate_by_id[identity].data_owner_id is not None
            ]
            if assignments:
                assignments.sort(key=lambda item: item.owner_assignment_asset_id)
                by_owner: dict[int, _OwnerAssignment] = {}
                for assignment in assignments:
                    by_owner.setdefault(assignment.owner_id, assignment)
                resolved[root] = list(by_owner.values())
            else:
                unresolved[root] = frontier
        if not unresolved:
            frontier_by_root = {}
            break

        parent_rows = db.execute(
            select(AssetRelationship.target_asset_id, AssetRelationship.source_asset_id)
            .join(
                AssetRelationshipType,
                AssetRelationshipType.id == AssetRelationship.relationship_type_id,
            )
            .where(
                AssetRelationship.target_asset_id.in_(
                    set().union(*unresolved.values())
                ),
                AssetRelationshipType.code == "contains",
            )
        ).all()
        parents_by_child: dict[int, set[int]] = defaultdict(set)
        for child_id, parent_id in parent_rows:
            parents_by_child[child_id].add(parent_id)

        next_frontier: dict[int, set[int]] = {}
        for root, frontier in unresolved.items():
            parents = {
                parent_id
                for identity in frontier
                for parent_id in parents_by_child.get(identity, ())
                if parent_id not in visited_by_root[root]
            }
            if parents:
                visited_by_root[root].update(parents)
                next_frontier[root] = parents
            else:
                resolved[root] = []
        if not next_frontier:
            frontier_by_root = {}
            break
        examined_nodes += len(set().union(*next_frontier.values()))
        if examined_nodes > MAX_EVALUATED_OWNERSHIP_NODES:
            raise HTTPException(
                503, "Narrow the Source system filter to evaluate ownership safely"
            )
        frontier_by_root = next_frontier
    else:
        raise HTTPException(
            503, "Asset ownership depth exceeds the safe evaluation limit"
        )

    owner_ids = {
        assignment.owner_id
        for assignments in resolved.values()
        for assignment in assignments
    }
    users = (
        {
            user.id: user
            for user in db.scalars(select(User).where(User.id.in_(owner_ids)))
        }
        if owner_ids
        else {}
    )
    return resolved, users, asset_names


def get_data_sources_with_disabled_asset_owners(
    db: Session,
    actor: Principal,
    data: DataSourcesWithDisabledOwnersInput,
) -> DataSourcesWithDisabledOwnersResponse:
    """Rank Source systems by distinct active Assets with disabled effective owners."""
    _authorize(actor)
    if (
        data.source_system_id is not None
        and db.get(SourceSystem, data.source_system_id) is None
    ):
        raise HTTPException(404, "Source system not found")
    if data.data_domain_id is not None and db.get(Domain, data.data_domain_id) is None:
        raise HTTPException(404, "Data Domain not found")

    systems_query = select(SourceSystem)
    if data.source_system_id is not None:
        systems_query = systems_query.where(SourceSystem.id == data.source_system_id)
    if data.data_domain_id is not None:
        systems_query = systems_query.where(
            # A platform may host Assets from several domains, independently of its default.
            SourceSystem.id.in_(
                select(Asset.source_system_id).where(
                    Asset.effective_domain_id == data.data_domain_id
                )
            )
        )
    systems = list(
        db.scalars(systems_query.order_by(SourceSystem.name, SourceSystem.id))
    )
    if len(systems) > MAX_EVALUATED_RECORDS:
        raise HTTPException(
            503, "Narrow the Data Domain to evaluate ownership continuity safely"
        )
    assets_by_system: dict[int, list[Asset]] = {system.id: [] for system in systems}
    system_ids = list(assets_by_system)
    if system_ids:
        for asset in db.scalars(
            select(Asset)
            .where(
                Asset.source_system_id.in_(system_ids),
                Asset.status == "active",
                *(
                    [Asset.effective_domain_id == data.data_domain_id]
                    if data.data_domain_id is not None
                    else []
                ),
            )
            .order_by(Asset.source_system_id, Asset.id)
        ):
            if asset.source_system_id is not None:
                assets_by_system[asset.source_system_id].append(asset)
    asset_count = sum(map(len, assets_by_system.values()))
    if asset_count > MAX_EVALUATED_RECORDS:
        raise HTTPException(
            503, "Narrow the Source system filter to evaluate ownership safely"
        )
    owners_by_asset, users, owner_asset_names = _effective_owners(
        db, [asset for assets in assets_by_system.values() for asset in assets]
    )
    asset_by_id = {
        asset.id: asset for assets in assets_by_system.values() for asset in assets
    }

    findings: list[DataSourceContinuityItem] = []
    for system in systems:
        assets = assets_by_system[system.id]
        disabled_owner_ids: set[int] = set()
        enabled_owner_ids: set[int] = set()
        affected_evidence: list[OwnershipEvidence] = []
        unowned_assets = 0
        owner_status_unavailable_assets = 0
        for asset in assets:
            assignments = owners_by_asset.get(asset.id, [])
            if not assignments:
                unowned_assets += 1
                continue
            if any(assignment.owner_id not in users for assignment in assignments):
                owner_status_unavailable_assets += 1
            disabled_assignments = [
                assignment
                for assignment in assignments
                if assignment.owner_id in users
                and users[assignment.owner_id].is_disabled
            ]
            enabled_owner_ids.update(
                assignment.owner_id
                for assignment in assignments
                if assignment.owner_id in users
                and not users[assignment.owner_id].is_disabled
            )
            if not disabled_assignments:
                continue
            disabled_owner_ids.update(
                assignment.owner_id for assignment in disabled_assignments
            )
            for assignment in disabled_assignments:
                user = users[assignment.owner_id]
                assigned_asset_id = assignment.owner_assignment_asset_id
                affected_evidence.append(
                    OwnershipEvidence(
                        asset_id=asset.id,
                        asset_name=asset.display_name or asset.name,
                        asset_url=mcp_service.marketplace_url("data_asset", asset.id),
                        owner_id=user.id,
                        owner_name=_display_name(user),
                        owner_status="disabled",
                        ownership_type=(
                            "direct" if assigned_asset_id == asset.id else "inherited"
                        ),
                        owner_assignment_asset_id=assigned_asset_id,
                        owner_assignment_asset_name=owner_asset_names.get(
                            assigned_asset_id,
                            asset_by_id.get(assigned_asset_id, asset).name,
                        ),
                    )
                )
        affected_asset_count = len({item.asset_id for item in affected_evidence})
        if affected_asset_count < data.minimum_affected_assets:
            continue
        evidence = affected_evidence[:MAX_EVIDENCE_PER_ITEM]
        findings.append(
            DataSourceContinuityItem(
                source_system_id=system.id,
                source_system_name=system.name,
                source_system_url=mcp_service.marketplace_url(
                    "source_system", system.id
                ),
                source_system_is_active=system.is_active,
                total_linked_active_assets=len(assets),
                assets_with_disabled_owners=affected_asset_count,
                percentage_assets_with_disabled_owners=(
                    Decimal(affected_asset_count) * 100 / Decimal(len(assets))
                ).quantize(Decimal("0.01")),
                distinct_disabled_owners=len(disabled_owner_ids),
                distinct_enabled_owners=len(enabled_owner_ids),
                unowned_assets=unowned_assets,
                owner_status_unavailable_assets=owner_status_unavailable_assets,
                evidence=evidence,
                evidence_truncated=len(affected_evidence) > len(evidence),
                recommendation=(
                    "Review the disabled Data Owner assignments and reassign ownership "
                    "where appropriate. Unowned Assets are counted separately."
                ),
            )
        )
    findings.sort(
        key=lambda item: (
            -item.assets_with_disabled_owners,
            -item.distinct_disabled_owners,
            item.source_system_name.casefold(),
            item.source_system_id,
        )
    )
    total = len(findings)
    return DataSourcesWithDisabledOwnersResponse(
        items=findings[data.offset : data.offset + data.limit],
        metadata=ContinuityMetadata(
            threshold_used=data.minimum_affected_assets,
            filters_applied={
                "source_system_id": data.source_system_id,
                "data_domain_id": data.data_domain_id,
            },
            statuses_counted=["disabled"],
            unsupported_statuses=["inactive"],
            deduplication_basis=(
                "Each active Asset counts once per Source system; each distinct effective "
                "owner counts once per Asset and once per Source system."
            ),
            total=total,
            limit=data.limit,
            offset=data.offset,
            returned=len(findings[data.offset : data.offset + data.limit]),
            has_more=data.offset + data.limit < total,
            generated_at=datetime.now(UTC),
        ),
        limitations=[
            "Only active linked Assets are evaluated; archived, deprecated and missing Assets are excluded.",
            "The User model has no separate inactive status. Disabled counts use User.is_disabled=true; login history is not an inactivity proxy.",
            "An assignment whose User record is unavailable is excluded from status counts and is not treated as unowned.",
            "Evidence is capped at 10 disabled owner assignments per Source system; counts cover the full evaluated population.",
        ],
    )


def get_data_domains_with_disabled_stewards(
    db: Session,
    actor: Principal,
    data: DataDomainsWithDisabledStewardsInput,
) -> DataDomainsWithDisabledStewardsResponse:
    """Rank Data Domains by disabled direct Steward and Lead Data Steward assignments."""
    _authorize(actor)
    if data.data_domain_id is not None and db.get(Domain, data.data_domain_id) is None:
        raise HTTPException(404, "Data Domain not found")
    domains_query = select(Domain)
    if data.data_domain_id is not None:
        domains_query = domains_query.where(Domain.id == data.data_domain_id)
    domains = list(db.scalars(domains_query.order_by(Domain.name, Domain.id)))
    if len(domains) > MAX_EVALUATED_RECORDS:
        raise HTTPException(503, "Narrow the Data Domain filter to evaluate safely")
    domain_ids = [domain.id for domain in domains]
    assignments_by_domain: dict[int, list[tuple[UserDomainResponsibility, User]]] = {
        identity: [] for identity in domain_ids
    }
    assignment_count = 0
    if domain_ids:
        for assignment, user in db.execute(
            select(UserDomainResponsibility, User)
            .join(User, User.id == UserDomainResponsibility.user_id)
            .where(
                UserDomainResponsibility.domain_id.in_(domain_ids),
                UserDomainResponsibility.role.in_(("steward", "lead_data_steward")),
            )
            .order_by(
                UserDomainResponsibility.domain_id,
                UserDomainResponsibility.role,
                UserDomainResponsibility.id,
            )
        ):
            assignments_by_domain[assignment.domain_id].append((assignment, user))
            assignment_count += 1
    if assignment_count > MAX_EVALUATED_RECORDS:
        raise HTTPException(
            503, "Narrow the Data Domain filter to evaluate stewardship safely"
        )

    findings: list[DataDomainContinuityItem] = []
    for domain in domains:
        rows = assignments_by_domain[domain.id]
        disabled_by_role = {
            "steward": [
                (assignment, user)
                for assignment, user in rows
                if assignment.role == "steward" and user.is_disabled
            ],
            "lead_data_steward": [
                (assignment, user)
                for assignment, user in rows
                if assignment.role == "lead_data_steward" and user.is_disabled
            ],
        }
        enabled_by_role = {
            role: [
                (assignment, user)
                for assignment, user in rows
                if assignment.role == role and not user.is_disabled
            ]
            for role in ("steward", "lead_data_steward")
        }
        affected = [
            (assignment, user)
            for records in disabled_by_role.values()
            for assignment, user in records
        ]
        if len(affected) < data.minimum_affected_role_assignments:
            continue
        affected_people = {user.id for _, user in affected}
        evidence: list[StewardshipEvidence] = []
        for assignment, user in affected:
            if len(evidence) >= MAX_EVIDENCE_PER_ITEM:
                break
            if not _is_steward_role(assignment.role):
                continue
            evidence.append(
                StewardshipEvidence(
                    assignment_id=assignment.id,
                    user_id=user.id,
                    user_name=_display_name(user),
                    user_status="disabled",
                    role=assignment.role,
                    role_label=(
                        "Data Steward"
                        if assignment.role == "steward"
                        else "Lead Data Steward"
                    ),
                )
            )
        has_enabled_lead = bool(enabled_by_role["lead_data_steward"])
        has_enabled_steward = bool(
            enabled_by_role["steward"] or enabled_by_role["lead_data_steward"]
        )
        findings.append(
            DataDomainContinuityItem(
                data_domain_id=domain.id,
                data_domain_name=domain.name,
                data_domain_url=mcp_service.marketplace_url("domain", domain.id),
                total_data_steward_assignments=sum(
                    assignment.role == "steward" for assignment, _ in rows
                ),
                total_lead_data_steward_assignments=sum(
                    assignment.role == "lead_data_steward" for assignment, _ in rows
                ),
                disabled_data_steward_assignments=len(disabled_by_role["steward"]),
                disabled_lead_data_steward_assignments=len(
                    disabled_by_role["lead_data_steward"]
                ),
                enabled_data_steward_assignments=len(enabled_by_role["steward"]),
                enabled_lead_data_steward_assignments=len(
                    enabled_by_role["lead_data_steward"]
                ),
                affected_people=len(affected_people),
                affected_role_assignments=len(affected),
                has_enabled_lead_data_steward=has_enabled_lead,
                has_enabled_data_steward_or_lead=has_enabled_steward,
                evidence=evidence,
                evidence_truncated=len(affected) > len(evidence),
                recommendation=(
                    "Review the disabled Steward and Lead Data Steward assignments "
                    "and reassign affected roles where appropriate."
                ),
            )
        )
    findings.sort(
        key=lambda item: (
            -item.affected_role_assignments,
            -item.affected_people,
            item.data_domain_name.casefold(),
            item.data_domain_id,
        )
    )
    total = len(findings)
    page = findings[data.offset : data.offset + data.limit]
    return DataDomainsWithDisabledStewardsResponse(
        items=page,
        metadata=ContinuityMetadata(
            threshold_used=data.minimum_affected_role_assignments,
            filters_applied={"data_domain_id": data.data_domain_id},
            statuses_counted=["disabled"],
            unsupported_statuses=["inactive"],
            deduplication_basis=(
                "Each direct role assignment counts once; affected people are distinct "
                "User IDs per Data Domain, including a person assigned to both roles once."
            ),
            total=total,
            limit=data.limit,
            offset=data.offset,
            returned=len(page),
            has_more=data.offset + data.limit < total,
            generated_at=datetime.now(UTC),
        ),
        limitations=[
            "Only direct Steward and Lead Data Steward assignments on each Data Domain are evaluated; responsibilities are not inherited.",
            "The User model has no separate inactive status. Disabled counts use User.is_disabled=true; login history is not an inactivity proxy.",
            "Enabled role coverage is reported explicitly; a disabled assignment alone does not establish that active coverage is absent.",
            "Evidence is capped at 10 affected assignments per Data Domain; counts cover the full evaluated population.",
        ],
    )
