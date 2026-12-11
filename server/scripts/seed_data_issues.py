"""Add a repeatable historical Data Issue cohort to an existing development catalogue.

No catalogue prerequisites are created, updated or reset. Historical rows are
inserted directly because workflow/comment commands commit and timestamp at wall
clock time. Authorization, lifecycle and reference invariants are checked before
commit. Audit receipts retain the actual import time; timeline events retain the
historical scenario time. Manifests are immutable DataIssueEvents, not titles or
custom human-readable references. See docs/demo-data-issue-seeds.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast

from sqlalchemy import Table, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.assets.model import Asset, AssetRelationship, AssetType
from app.audit.model import AuditRecord
from app.audit.service import set_audit_actor
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.comments import repository as comment_repository
from app.comments import service as comment_service
from app.comments.entity_types import COMMENTABLE_ENTITY_TYPES
from app.comments.models import Comment, CommentRevision
from app.core.config import application_environment
from app.core.database.locks import AdvisoryLock
from app.core.database.migrations import require_current_revision
from app.core.database.session import engine
from app.core.database.timestamps import preserve_updated_at
from app.data_issues.authorization import DataIssuePermission
from app.data_issues.model import (
    DataIssue,
    DataIssueAction,
    DataIssueEvent,
    DataIssueEvidence,
    DataIssueExternalLink,
    DataIssueQualityCondition,
    DataIssueQualityOccurrence,
    DataIssueRevision,
    DataIssueSubject,
    quality_fingerprint,
)
from app.data_issues.service import (
    _business_state,
    _person_name,
    issue_snapshot,
    permissions,
    snapshot_from_state,
    subject_read,
    target,
)
from app.data_products.model import DataProduct, DataProductAsset
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.scoring import (
    ASSESSMENT_FIELDS,
    load_asset_qualities,
    lock_quality_assets,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.reference_data_issues import (
    BASELINE_DOMAIN_KEYS,
    BUSINESS_CONTEXT,
    DEVIATIONS,
    EXPECTED_CATEGORY,
    EXPECTED_OUTCOME,
    EXPECTED_SEVERITY,
    EXPECTED_STATUS,
    EXPECTED_SUBJECT,
    MANIFEST_EVENT,
    SCENARIOS,
    SEED_MARKER,
    IssuePlan,
    build_plan,
)
from scripts.reference_domain_data_products import PRODUCTS
from scripts.seed_reference_data import DOMAINS

Manifest = dict[str, object]
LIFECYCLE_VERSION = 3
# Preserve source records, existing collaboration and any pre-existing issues, not merely their row counts.
PRESERVED_MODELS = (
    Domain,
    User,
    UserDomainResponsibility,
    ApplicationDomain,
    UserApplicationDomainResponsibility,
    DataProduct,
    DataProductAsset,
    Asset,
    AssetRelationship,
    SourceSystem,
    Glossary,
    BusinessTerm,
    BusinessTermRevision,
    UseCase,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
    DataQualityAssessment,
    Comment,
    CommentRevision,
    AuditRecord,
    DataIssue,
    DataIssueSubject,
    DataIssueAction,
    DataIssueEvidence,
    DataIssueExternalLink,
    DataIssueQualityCondition,
    DataIssueQualityOccurrence,
    DataIssueEvent,
    DataIssueRevision,
)


@dataclass(frozen=True)
class QualityHistory:
    check: DataQualityCheck
    asset: Asset
    observations: tuple[DataQualityResult, ...]


@dataclass(frozen=True)
class DomainInventory:
    domain: Domain
    members: tuple[User, ...]
    verifier: User
    domain_owner: User
    products: tuple[DataProduct, ...]
    assets: tuple[Asset, ...]
    glossaries: tuple[Glossary, ...]
    terms: tuple[BusinessTerm, ...]
    sources: tuple[SourceSystem, ...]
    use_cases: tuple[UseCase, ...]
    quality: tuple[QualityHistory, ...]


@dataclass
class SeededIssue:
    plan: IssuePlan
    inventory: DomainInventory
    issue: DataIssue
    subject: object
    subject_id: int
    subject_name: str
    reporter: User
    owner: User | None
    end: datetime
    comments: list[Comment]
    actions: list[DataIssueAction]
    evidence: list[DataIssueEvidence]
    events: list[DataIssueEvent]
    occurrences: list[DataIssueQualityOccurrence]
    condition: DataIssueQualityCondition | None = None
    quality: QualityHistory | None = None


def utc_naive(value: datetime) -> datetime:
    """Store all scenario times in the same naive-UTC convention as the ORM."""
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def manifest_ids(data: Manifest, field: str) -> list[int]:
    """Reject damaged manifests rather than re-creating or adopting ambiguous records."""
    values = data.get(field)
    if not isinstance(values, list) or any(
        not isinstance(value, int) for value in values
    ):
        raise RuntimeError(
            f"Invalid seed manifest {field}; no records were overwritten"
        )
    return cast(list[int], values)


def manifests(db: Session) -> dict[str, tuple[DataIssueEvent, Manifest]]:
    """Identify the cohort by immutable provenance, never by editable titles."""
    found: dict[str, tuple[DataIssueEvent, Manifest]] = {}
    for event in db.scalars(
        select(DataIssueEvent).where(DataIssueEvent.event_type == MANIFEST_EVENT)
    ):
        if (
            not isinstance(event.new_value, dict)
            or event.new_value.get("seed") != SEED_MARKER
        ):
            continue
        data = cast(Manifest, event.new_value)
        key = data.get("key")
        if not isinstance(key, str) or key in found:
            raise RuntimeError("Duplicate or invalid Data Issue demo manifest")
        issue = db.get(DataIssue, event.issue_id)
        if issue is None or issue.reference != event.issue_reference:
            raise RuntimeError(
                f"Seed issue {key} was removed; restore its history explicitly before rerunning"
            )
        found[key] = (event, data)
    return found


def reference_time(
    existing: dict[str, tuple[DataIssueEvent, Manifest]], requested: datetime | None
) -> datetime:
    """A rerun retains the original calendar and cannot shift deadlines over manual work."""
    stored = {str(data["reference_time"]) for _, data in existing.values()}
    if len(stored) > 1:
        raise RuntimeError("Seed manifests disagree on their reference timestamp")
    original = utc_naive(datetime.fromisoformat(next(iter(stored)))) if stored else None
    requested = utc_naive(requested) if requested is not None else None
    if original is not None and requested is not None and requested != original:
        raise RuntimeError(
            f"Existing cohort is anchored to {original.isoformat()}Z; refresh is intentionally unsupported"
        )
    result = original or requested or utc_naive(datetime.now(UTC))
    if result > utc_naive(datetime.now(UTC)):
        raise RuntimeError("The demo reference timestamp cannot be in the future")
    return result


def quality_history(
    db: Session, domain: Domain, at: datetime
) -> tuple[QualityHistory, ...]:
    """Use real repeated failed observations, adding a genuine later pass only when one exists."""
    grouped: dict[int, tuple[DataQualityCheck, Asset, list[DataQualityResult]]] = {}
    rows = db.execute(
        select(DataQualityCheck, Asset, DataQualityResult)
        .join(Asset, Asset.id == DataQualityCheck.asset_id)
        .join(SourceSystem, SourceSystem.id == Asset.source_system_id)
        .join(DataQualityResult, DataQualityResult.check_id == DataQualityCheck.id)
        .where(
            Asset.effective_domain_id == domain.id,
            DataQualityCheck.status == "active",
            DataQualityResult.executed_at >= at - timedelta(days=89),
            DataQualityResult.executed_at <= at - timedelta(hours=8),
        )
        .order_by(
            DataQualityCheck.id, DataQualityResult.executed_at, DataQualityResult.id
        )
    )
    for check, asset, observation in rows:
        grouped.setdefault(check.id, (check, asset, []))[2].append(observation)
    candidates = []
    for check, asset, observations in grouped.values():
        failures = [row for row in observations if row.outcome in {"fail", "error"}]
        if len(failures) < 2:
            continue
        selected = failures[:2]
        passing = next(
            (
                row
                for row in observations
                if row.outcome == "pass" and row.executed_at > selected[-1].executed_at
            ),
            None,
        )
        if passing is not None:
            selected.append(passing)
        candidates.append(QualityHistory(check, asset, tuple(selected)))
    # Prefer different physical Assets before choosing another failing Check on the same Asset.
    distinct: list[QualityHistory] = []
    repeated: list[QualityHistory] = []
    seen: set[int] = set()
    for item in candidates:
        (repeated if item.asset.id in seen else distinct).append(item)
        seen.add(item.asset.id)
    return tuple(distinct + repeated)


def preflight(
    db: Session, at: datetime, plan: tuple[IssuePlan, ...]
) -> dict[str, DomainInventory]:
    """Resolve actual prerequisite identities and authority before staging any changes."""
    result: dict[str, DomainInventory] = {}
    for definition in DOMAINS:
        domains = list(db.scalars(select(Domain).where(Domain.name == definition.name)))
        parent = (
            db.scalar(
                select(Domain).where(
                    Domain.name
                    == next(
                        item.name
                        for item in DOMAINS
                        if item.key == definition.parent_key
                    )
                )
            )
            if definition.parent_key is not None
            else None
        )
        if (
            len(domains) != 1
            or definition.parent_key is not None
            and parent is None
            or domains[0].parent_domain_id != (parent.id if parent else None)
        ):
            raise RuntimeError(
                f"Expected one canonical Data Domain {definition.name!r} with its declared parent; run seed_reference_data first"
            )
        domain = domains[0]
        memberships = list(
            db.execute(
                select(UserDomainResponsibility, User)
                .join(User, User.id == UserDomainResponsibility.user_id)
                .where(
                    UserDomainResponsibility.domain_id == domain.id,
                    User.is_disabled.is_(False),
                )
                .order_by(User.id)
            )
        )
        people = {person.id: person for _, person in memberships}
        verifier = next(
            (
                person
                for role, person in memberships
                if role.role == "lead_data_steward"
            ),
            None,
        )
        owner = next(
            (
                person
                for role, person in memberships
                if role.role == "data_domain_owner"
            ),
            None,
        )
        products = tuple(
            db.scalars(
                select(DataProduct)
                .where(
                    DataProduct.domain_id == domain.id,
                    DataProduct.name.in_(
                        [
                            item.name
                            for item in PRODUCTS
                            if item.domain_key == definition.key
                        ]
                    ),
                )
                .order_by(DataProduct.id)
            )
        )
        assets = tuple(
            db.scalars(
                select(Asset)
                .join(SourceSystem, SourceSystem.id == Asset.source_system_id)
                .join(AssetType, AssetType.id == Asset.asset_type_id)
                .where(
                    Asset.effective_domain_id == domain.id,
                    AssetType.code == "table",
                    Asset.status != "archived",
                )
                .order_by(Asset.id)
            )
        )
        glossaries = tuple(
            db.scalars(
                select(Glossary)
                .where(Glossary.domain_id == domain.id)
                .order_by(Glossary.id)
            )
        )
        terms = tuple(
            db.scalars(
                select(BusinessTerm)
                .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
                .join(
                    BusinessTermRevision,
                    BusinessTermRevision.id == BusinessTerm.published_revision_id,
                )
                .where(
                    Glossary.domain_id == domain.id,
                    BusinessTerm.archived.is_(False),
                    BusinessTermRevision.state == "published",
                    BusinessTermRevision.created_at <= at,
                )
                .order_by(BusinessTerm.id)
            )
        )
        sources = tuple(
            db.scalars(
                select(SourceSystem)
                .where(
                    SourceSystem.id.in_(
                        select(Asset.source_system_id).where(
                            Asset.effective_domain_id == domain.id
                        )
                    )
                )
                .order_by(SourceSystem.id)
            )
        )
        use_cases = tuple(
            db.scalars(
                select(UseCase)
                .where(UseCase.domain_id == domain.id)
                .order_by(UseCase.id)
            )
        )
        histories = quality_history(db, domain, at)
        need_quality = sum(
            item.automated for item in plan if item.domain_key == definition.key
        )
        missing = [
            description
            for satisfied, description in (
                (
                    len(products)
                    == sum(item.domain_key == definition.key for item in PRODUCTS),
                    f"all canonical Products (found {len(products)}; run scripts.seed_domain_data_products)",
                ),
                (
                    bool(assets),
                    "physical tables (run scripts.seed_application_domains_and_daps, then scripts.seed_dap_technical_assets)",
                ),
                (
                    bool(glossaries),
                    "Glossaries (run scripts.seed_reference_data)",
                ),
                (
                    bool(terms),
                    f"published Term revisions created by {at.isoformat()}Z (run scripts.seed_reference_data; an explicit --reference-time must not precede the revisions)",
                ),
                (
                    bool(sources),
                    "Source Systems (run scripts.seed_application_domains_and_daps)",
                ),
                (
                    bool(people),
                    "enabled responsibility holders (check Domain assignments and account status)",
                ),
                (
                    verifier is not None,
                    "enabled Lead Data Steward (check Domain assignments and account status)",
                ),
                (
                    owner is not None,
                    "enabled Domain Owner (check Domain assignments and account status)",
                ),
            )
            if not satisfied
        ]
        if missing:
            raise RuntimeError(
                f"{definition.name}: missing prerequisites: {'; '.join(missing)}"
            )
        assert verifier is not None and owner is not None
        if len(histories) < need_quality:
            raise RuntimeError(
                f"{definition.name}: need {need_quality} active Checks with at least two real failed observations in the 89-day window, found {len(histories)}; run the existing domain DQ demo seed for this reference window"
            )
        if (
            any(
                item.subject_type == "use_case" and item.domain_key == definition.key
                for item in plan
            )
            and not use_cases
        ):
            raise RuntimeError(
                f"{definition.name}: existing Use Cases are required; run seed_reference_data first"
            )
        result[definition.key] = DomainInventory(
            domain,
            tuple(people.values()),
            verifier,
            owner,
            products,
            assets,
            glossaries,
            terms,
            sources,
            use_cases,
            histories,
        )
    return result


def inventory_report(inventory: dict[str, DomainInventory]) -> list[dict[str, object]]:
    """Print eligible source counts and identities without credentials or private source data."""
    return [
        {
            "domain": item.domain.name,
            "domain_id": item.domain.id,
            "products": len(item.products),
            "physical_tables": len(item.assets),
            "glossaries": len(item.glossaries),
            "published_terms": len(item.terms),
            "eligible_people": len(item.members),
            "repeated_failure_checks": len(item.quality),
            "use_cases": len(item.use_cases),
        }
        for item in inventory.values()
    ]


def snapshot(db: Session) -> dict[str, dict[int, str]]:
    """Fingerprint existing persisted rows; only new rows may differ after the seed."""
    result: dict[str, dict[int, str]] = {}
    for model in PRESERVED_MODELS:
        table: Table = model.__table__
        rows = db.execute(select(table).order_by(table.c.id))
        result[table.name] = {
            row._mapping["id"]: hashlib.sha256(repr(tuple(row)).encode()).hexdigest()
            for row in rows
        }
    return result


def assert_preserved(
    before: dict[str, dict[int, str]], after: dict[str, dict[int, str]]
) -> None:
    """Abort the transaction if any existing record was altered or removed."""
    for table, rows in before.items():
        if any(
            after[table].get(identity) != digest for identity, digest in rows.items()
        ):
            raise RuntimeError(
                f"Existing records in {table} changed; the seed must be additive"
            )


def event(
    db: Session,
    record: SeededIssue,
    kind: str,
    at: datetime,
    actor: User | None,
    *,
    new: object = None,
    previous: object = None,
    reason: str | None = None,
) -> DataIssueEvent:
    """Append an actor/issue snapshot at its historical time without editing immutable events."""
    row = DataIssueEvent(
        issue_id=record.issue.id,
        issue_reference=record.issue.reference,
        event_type=kind,
        occurred_at=at,
        actor_kind="user" if actor else "system",
        actor_id=actor.id if actor else None,
        actor_name=_person_name(actor) if actor else None,
        new_value=new,
        previous_value=previous,
        reason=reason,
        created_at=at,
        updated_at=at,
    )
    db.add(row)
    record.events.append(row)
    return row


def subject_link(
    db: Session,
    record: SeededIssue,
    kind: str,
    identity: int,
    role: str,
    *,
    at: datetime | None = None,
) -> None:
    """Link only readable, existing catalogue identities and never duplicate the primary subject."""
    target(db, record.reporter, kind, identity)
    column = getattr(DataIssueSubject, f"{kind}_id")
    if (
        db.scalar(
            select(DataIssueSubject.id).where(
                DataIssueSubject.issue_id == record.issue.id,
                column == identity,
                DataIssueSubject.role.in_(("PRIMARY", role)),
            )
        )
        is not None
    ):
        return
    db.add(
        DataIssueSubject(
            issue_id=record.issue.id,
            role=role,
            created_at=at or record.issue.created_at,
            updated_at=at or record.issue.created_at,
            **{f"{kind}_id": identity},
        )
    )
    db.flush()


def moment(record: SeededIssue, fraction: float) -> datetime:
    """Place story decisions between the report and its last historical activity."""
    return utc_naive(
        record.issue.created_at + (record.end - record.issue.created_at) * fraction
    )


def scenario(
    spec: IssuePlan, quality: QualityHistory | None
) -> tuple[str, str, str, str]:
    """Use the actual monitored rule, or an enterprise concern from the domain's catalogue."""
    if quality is not None:
        dimension = {
            "completeness": "COMPLETENESS",
            "uniqueness": "UNIQUENESS",
            "freshness": "TIMELINESS",
            "range": "VALIDITY",
            "accuracy": "ACCURACY",
            "consistency": "CONSISTENCY",
            "validity": "VALIDITY",
            "integrity": "INTEGRITY",
        }.get(quality.check.check_type or "", "OTHER")
        return (
            quality.check.name,
            dimension,
            f"the {quality.check.name} rule has repeated retained failing or error observations in the affected asset",
            f"apply the {quality.check.name} rule consistently in the source transformation",
        )
    heading, dimension, concern, correction = SCENARIOS[spec.domain_key][spec.slot]
    if spec.subject_type in {"business_term", "glossary"}:
        return (
            f"Inconsistent interpretation of {BUSINESS_CONTEXT[spec.domain_key][3]}",
            "CONSISTENCY",
            f"consumers apply different effective-date and population boundaries to {BUSINESS_CONTEXT[spec.domain_key][3]}, producing divergent reporting totals",
            "align consuming calculations with the reviewed definition and document the agreed population boundary",
        )
    if spec.subject_type == "use_case":
        return (
            f"Missing reporting inputs for {BUSINESS_CONTEXT[spec.domain_key][0]}",
            "AVAILABILITY",
            "the linked published data does not provide the historical population required for the consuming analysis",
            "restore the affected historical input population and validate its availability before consumer delivery",
        )
    return heading, dimension, concern, correction


def create_record(
    db: Session,
    spec: IssuePlan,
    inventory: DomainInventory,
    at: datetime,
    quality: QualityHistory | None,
) -> SeededIssue:
    """Create the concern and its primary subject together, using only resolved catalogue data."""
    pools = {
        "data_product": inventory.products,
        "asset": inventory.assets,
        "business_term": inventory.terms,
        "glossary": inventory.glossaries,
        "data_domain": (inventory.domain,),
        "source_system": inventory.sources,
        "use_case": inventory.use_cases,
    }
    entity = (
        quality.asset
        if quality
        else pools[spec.subject_type][spec.slot % len(pools[spec.subject_type])]
    )
    identity = cast(int, entity.id)
    name = cast(str, entity.name)
    person = inventory.members[(spec.slot + spec.index % 10) % len(inventory.members)]
    reporter = inventory.members[(spec.slot + 2) % len(inventory.members)]
    if spec.assigned and reporter.id == person.id:
        reporter = inventory.members[(spec.slot + 3) % len(inventory.members)]
    activity = BUSINESS_CONTEXT[spec.domain_key][0]
    heading, dimension, concern, correction = scenario(spec, quality)
    title = f"{heading} in {name}"
    if quality:
        title = f"{quality.check.name}: recurring observations on {name}"
        concern = f"Check {quality.check.name!r} has at least two retained failing/error observations for {name!r}; its measured outcomes are linked without changing them"
    if len(title) > 255:
        raise RuntimeError(f"The resolved title for {spec.key} exceeds the API limit")
    created = (
        quality.observations[0].executed_at
        if quality
        else at - timedelta(days=spec.age_days, hours=spec.index % 18)
    )
    # Freshly published definitions can support a review up to the reference time, never after it.
    # Reserve a deterministic ordering window after definitions published exactly at the anchor.
    end = at + timedelta(milliseconds=1)
    if end > datetime.now(UTC).replace(tzinfo=None):
        raise RuntimeError("Published definitions need a historical ordering window")
    if created >= end:
        raise RuntimeError(
            f"{spec.key}: no historical time remains after the first observation"
        )
    target_at = (
        at - timedelta(days=1 + spec.index % 15)
        if spec.target == "overdue"
        else at + timedelta(days=5 + spec.index % 31)
        if spec.target == "future"
        else created + timedelta(days=7)
        if spec.target == "closed"
        else None
    )
    # Keep demo deadlines on whole seconds while retaining precise historical ordering.
    if target_at is not None:
        target_at = target_at.replace(microsecond=0)
    # Finish the previous participant's history before attributing the next issue.
    db.flush()
    set_audit_actor(db, inventory.verifier)
    issue = DataIssue(
        title=title,
        description=f"Consumers of {name} report that {concern}. "
        + (
            "The initial scope still needs to be confirmed by the responsible domain."
            if spec.status == "NEW"
            else "Triage isolates the affected scope to historical records carried forward from the previous source release; the current-period population is reviewed separately."
        ),
        observed_outcome=f"In {name}, {concern}. The affected output cannot be used without a separate reconciliation.",
        expected_state=f"The team must {correction} so that {name} meets the agreed rules before publication for {activity}.",
        business_impact=f"Analysts preparing {activity} must reconcile the affected population manually, delaying review and reducing confidence in the published output.",
        category=spec.category,
        quality_dimension=dimension,
        severity=spec.severity,
        priority=spec.priority,
        data_domain_id=inventory.domain.id,
        owner_id=person.id if spec.assigned else None,
        suggested_assignee_id=person.id if spec.suggested else None,
        reporter_id=None if spec.automated else reporter.id,
        origin="DQ_MONITORING" if spec.automated else "MANUAL",
        status=spec.status,
        closure_outcome=spec.outcome,
        target_at=target_at,
        acceptance_criteria=f"No exceptions remain in the affected historical population of {name}; current-period records meet the same {dimension.lower()} rule and reconcile to the authoritative source."
        if spec.assigned
        else None,
        root_cause=f"The source-release transformation does not apply the agreed validation to the affected historical population in {name}."
        if spec.status in {"IN_PROGRESS", "VERIFICATION", "CLOSED"}
        else None,
        remediation_approach=f"The team will {correction}, reprocess the affected historical population in {name}, and add a pre-publication {dimension.lower()} control."
        if spec.assigned
        else None,
        responsible_team_name=f"{inventory.domain.name} data operations"
        if spec.assigned
        else None,
        has_dependencies=spec.blocked if spec.assigned else None,
        dependency_description=f"The historical correction requires the next approved release of {inventory.sources[0].name}; source operations must confirm the archive is available."
        if spec.blocked
        else None,
        planning_notes=f"Limit the backfill to the affected source-release population in {name}; compare current-period records separately before publication."
        if spec.assigned
        else None,
        blocked_reason=f"Waiting for the {inventory.sources[0].name} release window to validate {correction} with the responsible team."
        if spec.blocked
        else None,
        created_at=created,
        updated_at=end,
    )
    db.add(issue)
    db.flush()
    record = SeededIssue(
        spec,
        inventory,
        issue,
        entity,
        identity,
        name,
        reporter,
        person if spec.assigned else None,
        end,
        [],
        [],
        [],
        [],
        [],
        quality=quality,
    )
    subject_link(db, record, spec.subject_type, identity, "PRIMARY")
    return record


def add_quality(db: Session, record: SeededIssue) -> None:
    """Group real repeated observations under the implemented canonical fingerprint in an isolated demo scope."""
    history = record.quality
    if history is None:
        return
    fingerprint, canonical = quality_fingerprint(
        history.check.id,
        history.asset.id,
        {"seed": SEED_MARKER, "scenario": record.plan.key},
    )
    if (
        db.scalar(
            select(DataIssueQualityCondition.id).where(
                DataIssueQualityCondition.fingerprint == fingerprint
            )
        )
        is not None
    ):
        raise RuntimeError(
            f"Orphan or conflicting demo DQ condition for {record.plan.key}; no condition was adopted"
        )
    condition = DataIssueQualityCondition(
        check_id=history.check.id,
        asset_id=history.asset.id,
        fingerprint=fingerprint,
        scope_json=canonical,
        active_issue_id=record.issue.id,
        created_at=record.issue.created_at,
        updated_at=record.end,
    )
    db.add(condition)
    db.flush()
    record.condition = condition
    opening = history.observations[0]
    evidence = DataIssueEvidence(
        issue_id=record.issue.id,
        evidence_type="INVESTIGATION",
        result_id=opening.id,
        explanation="The retained failing observation that opened this synthetic issue.",
        created_at=opening.executed_at,
        updated_at=opening.executed_at,
    )
    db.add(evidence)
    record.evidence.append(evidence)
    for observation in history.observations:
        occurrence = DataIssueQualityOccurrence(
            issue_id=record.issue.id,
            condition_id=condition.id,
            result_id=observation.id,
            detected_at=observation.executed_at,
            created_at=observation.executed_at,
            updated_at=observation.executed_at,
        )
        db.add(occurrence)
        record.occurrences.append(occurrence)
        passing = observation.outcome == "pass"
        event(
            db,
            record,
            "PASSING_OBSERVATION" if passing else "QUALITY_OBSERVATION",
            observation.executed_at,
            None,
            new={
                "result_id": observation.id,
                "outcome": observation.outcome,
                "condition_id": condition.id,
            },
        )
        if passing:
            evidence = DataIssueEvidence(
                issue_id=record.issue.id,
                evidence_type="VERIFICATION"
                if record.plan.status == "VERIFICATION"
                else "INVESTIGATION",
                result_id=observation.id,
                explanation=f"A real retained passing observation for {history.check.name}; it does not automatically close this synthetic issue or prove the wider consumer repair.",
                created_at=observation.executed_at,
                updated_at=observation.executed_at,
            )
            db.add(evidence)
            record.evidence.append(evidence)
    subject_link(
        db,
        record,
        "source_system",
        cast(int, history.asset.source_system_id),
        "ROOT_CAUSE",
    )


def add_actions(db: Session, record: SeededIssue) -> None:
    """Separate source correction, historical reconciliation and consumer validation accountability."""
    spec = record.plan
    context = BUSINESS_CONTEXT[spec.domain_key]
    heading, _, _, correction = scenario(spec, record.quality)
    steps = (
        (
            f"Confirm the source scope for {heading.lower()}",
            f"Confirm affected source-release records in {record.subject_name} with source operations and retain the authoritative mapping.",
        ),
        (
            correction.capitalize(),
            f"Apply the agreed correction in the transformation for {record.subject_name} and validate it in the test environment.",
        ),
        (
            f"Backfill affected {context[2]}",
            f"Reprocess only the historical source-release population in {record.subject_name}, preserving current-period records.",
        ),
        (
            f"Re-run validation for {heading.lower()}",
            f"Compare the corrected population in {record.subject_name} against the authoritative source and enable a pre-publication control.",
        ),
    )
    for index in range(spec.actions):
        title, description = steps[index]
        worker = record.inventory.members[
            (spec.slot + index + 1) % len(record.inventory.members)
        ]
        done = (
            spec.status == "VERIFICATION"
            or spec.outcome == "REMEDIATED"
            or (spec.status == "IN_PROGRESS" and index < spec.index % spec.actions)
        )
        status = (
            "DONE"
            if done
            else "BLOCKED"
            if spec.blocked and index == spec.actions - 1
            else "IN_PROGRESS"
            if spec.status == "IN_PROGRESS" and index == spec.index % spec.actions
            else "TODO"
        )
        at = (
            moment(record, 0.65 + index * 0.02)
            if status in {"DONE", "CANCELLED"}
            else moment(record, 0.30 if status == "TODO" else 0.48 + index * 0.005)
        )
        # Quality observations and earlier action events retain their original actor.
        db.flush()
        set_audit_actor(db, worker)
        added_at = moment(
            record, 0.34 if spec.actions >= 3 and index == spec.actions - 1 else 0.30
        )
        action = DataIssueAction(
            issue_id=record.issue.id,
            title=title,
            description=description,
            assigned_to_id=worker.id,
            status=status,
            target_at=record.issue.target_at,
            completion_summary=f"{description} The affected scope was reconciled and the result retained for domain review."
            if status == "DONE"
            else None,
            completed_at=at if status == "DONE" else None,
            cancellation_reason=f"The separate backfill for {record.subject_name} was unnecessary after scope review; validation is covered by the remaining correction action."
            if status == "CANCELLED"
            else None,
            created_at=added_at,
            updated_at=max(added_at, at),
        )
        db.add(action)
        db.flush()
        record.actions.append(action)
        if added_at > moment(record, 0.30):
            event(
                db,
                record,
                "ACTION_ADDED",
                added_at,
                worker,
                new={"action_id": action.id, "assigned_to_id": worker.id},
            )
        if status != "TODO":
            event(
                db,
                record,
                "ACTION_CHANGED",
                at,
                worker,
                new={"action_id": action.id, "status": status},
                reason=action.completion_summary
                or action.cancellation_reason
                or record.issue.blocked_reason,
            )


def add_evidence(db: Session, record: SeededIssue) -> datetime:
    """Retain notes and actual revision references, never invented uploads, tickets or URLs."""
    formal = record.plan.status == "VERIFICATION" or record.plan.outcome == "REMEDIATED"
    term = (
        record.subject
        if isinstance(record.subject, BusinessTerm)
        else record.inventory.terms[record.plan.slot % len(record.inventory.terms)]
    )
    assert isinstance(term, BusinessTerm)
    revision = db.get(BusinessTermRevision, term.published_revision_id)
    assert revision is not None
    # Preserve database precision so evidence never predates its referenced revision.
    latest = moment(record, 0.70)
    if record.plan.status != "NEW":
        at = (
            max(moment(record, 0.55), revision.created_at)
            if record.plan.subject_type == "business_term"
            else moment(record, 0.55)
        )
        note = DataIssueEvidence(
            issue_id=record.issue.id,
            evidence_type="INVESTIGATION",
            submitted_by=record.reporter.id,
            explanation=f"Synthetic scope review for {record.subject_name}: {BUSINESS_CONTEXT[record.plan.domain_key][0]} depends on the agreed definition of {term.name}. This is a scenario note, not a production test result.",
            business_term_revision_id=revision.id
            if record.plan.subject_type == "business_term"
            else None,
            created_at=at,
            updated_at=at,
        )
        db.add(note)
        record.evidence.append(note)
        event(
            db,
            record,
            "EVIDENCE_ADDED",
            at,
            record.reporter,
            new={"evidence_type": "INVESTIGATION"},
            reason=note.explanation,
        )
        latest = max(latest, at)
    if formal:
        at = max(moment(record, 0.75), revision.created_at)
        subject_link(db, record, "business_term", term.id, "AFFECTED", at=at)
        if at > record.end:
            raise RuntimeError(
                f"{record.plan.key}: the reference revision is too recent for coherent verification"
            )
        evidence = DataIssueEvidence(
            issue_id=record.issue.id,
            evidence_type="VERIFICATION",
            submitted_by=record.inventory.verifier.id,
            business_term_revision_id=revision.id,
            explanation=f"Synthetic acceptance walkthrough for {record.subject_name}: the Domain review uses the retained published {term.name} revision {revision.revision_number} as its semantic reference. The described correction and review are demonstration history, not a production deployment or new DQ measurement.",
            created_at=at,
            updated_at=at,
        )
        db.add(evidence)
        record.evidence.append(evidence)
        latest = max(latest, at)
        event(
            db,
            record,
            "EVIDENCE_ADDED",
            at,
            record.inventory.verifier,
            new={
                "business_term_revision_id": revision.id,
                "evidence_type": "VERIFICATION",
            },
        )
    db.flush()
    return latest


def add_lifecycle(db: Session, record: SeededIssue, last_evidence: datetime) -> None:
    """Record the six-stage workflow, including a scoped second repair after a failed review."""
    spec, issue = record.plan, record.issue
    event(
        db,
        record,
        "AUTOMATED_REPORT" if spec.automated else "CREATED",
        issue.created_at,
        None if spec.automated else record.reporter,
        new={"status": "NEW", "seed_scenario": spec.key},
    )
    alternative = spec.outcome in {"DUPLICATE", "INVALID", "WITHDRAWN"}
    path = ["TRIAGE", "PLANNED", "IN_PROGRESS", "VERIFICATION"]
    if spec.status == "NEW" or alternative:
        path = []
    elif spec.status != "CLOSED":
        path = path[: path.index(spec.status) + 1]
    elif spec.outcome == "RISK_ACCEPTED":
        path = path[:3]
    verification = max(
        moment(record, 0.85), last_evidence + (record.end - last_evidence) / 3
    )
    for status in path:
        at = (
            verification
            if status == "VERIFICATION"
            else moment(
                record, {"TRIAGE": 0.15, "PLANNED": 0.30, "IN_PROGRESS": 0.45}[status]
            )
        )
        event(
            db,
            record,
            {
                "TRIAGE": "TRIAGE_STARTED",
                "PLANNED": "PLANNING_COMPLETED",
                "IN_PROGRESS": "IN_PROGRESS",
                "VERIFICATION": "SUBMITTED_FOR_VERIFICATION",
            }[status],
            utc_naive(at),
            record.owner or record.inventory.verifier,
            new={"status": status},
        )
        if status == "TRIAGE":
            event(
                db,
                record,
                "EDITED",
                moment(record, 0.22),
                record.inventory.verifier,
                new={"description": issue.description, "severity": issue.severity},
                reason="Triage isolated the historical source-release scope and its business impact.",
            )
        elif status == "PLANNED":
            event(
                db,
                record,
                "PLANNING_EDITED",
                moment(record, 0.32),
                record.inventory.verifier,
                reason="Limit the repair to the migrated population and allow for the source-release dependency.",
            )
    if spec.blocked:
        event(
            db,
            record,
            "BLOCKED",
            moment(record, 0.60),
            record.owner,
            new={"reason": issue.blocked_reason},
        )
    if spec.status in {"IN_PROGRESS", "VERIFICATION", "CLOSED"}:
        event(
            db,
            record,
            "EDITED",
            moment(record, 0.56),
            record.inventory.verifier,
            new={
                "owner_id": issue.owner_id,
                "target_at": issue.target_at.isoformat() if issue.target_at else None,
            },
            reason="Source operations confirmed the historical scope; accountability transferred to the remediation owner and the target reflects the release dependency.",
        )
        if len(record.actions) >= 3:
            action = record.actions[2]
            action.title = f"Backfill only affected historical {BUSINESS_CONTEXT[spec.domain_key][2]}"
            event(
                db,
                record,
                "ACTION_CHANGED",
                moment(record, 0.57),
                record.owner,
                new={"action_id": action.id, "title": action.title},
                reason="Current-period records already meet the rule; restrict the backfill to the historical source-release population.",
            )
            action.updated_at = max(action.updated_at, moment(record, 0.57))
            flag_modified(action, "updated_at")
    if spec.status == "CLOSED":
        closer = (
            record.inventory.domain_owner
            if spec.outcome == "RISK_ACCEPTED"
            else record.inventory.verifier
        )
        close_at = (
            max(moment(record, 0.95), verification + (record.end - verification) / 2)
            if spec.outcome == "REMEDIATED"
            else moment(record, 0.95)
        )
        issue.closed_by, issue.closed_at = (
            closer.id,
            utc_naive(close_at),
        )
        assert issue.closed_at is not None
        if spec.outcome == "REMEDIATED":
            if spec.retry:
                failed_at = utc_naive(verification + (close_at - verification) / 4)
                event(
                    db,
                    record,
                    "VERIFICATION_REJECTED",
                    failed_at,
                    closer,
                    new={"status": "IN_PROGRESS", "verification_result": "FAILED"},
                    reason=f"Historical comparison of {record.subject_name} still found records using the previous source mapping; current-period validation alone did not cover the affected archive.",
                )
                worker = record.inventory.members[0]
                action_at = utc_naive(failed_at + (close_at - failed_at) / 4)
                completed_at = utc_naive(action_at + (close_at - action_at) / 3)
                action = DataIssueAction(
                    issue_id=issue.id,
                    title=f"Reprocess residual archived records in {record.subject_name}",
                    description="Apply the corrected mapping to the residual archive population identified by the first verification.",
                    assigned_to_id=worker.id,
                    status="DONE",
                    target_at=issue.target_at,
                    completion_summary="Residual archived records were reprocessed and reconciled against the source; no unmapped records remain.",
                    created_at=action_at,
                    completed_at=completed_at,
                    updated_at=completed_at,
                )
                db.add(action)
                db.flush()
                record.actions.append(action)
                event(
                    db,
                    record,
                    "ACTION_ADDED",
                    action_at,
                    worker,
                    new={"action_id": action.id},
                )
                event(
                    db,
                    record,
                    "ACTION_CHANGED",
                    completed_at,
                    worker,
                    new={"action_id": action.id, "status": "DONE"},
                    reason=action.completion_summary,
                )
                event(
                    db,
                    record,
                    "SUBMITTED_FOR_VERIFICATION",
                    utc_naive(completed_at + (close_at - completed_at) / 2),
                    record.owner,
                    new={"status": "VERIFICATION"},
                    reason="Residual archive repair is complete; repeat the full affected-period comparison.",
                )
            issue.verified_by, issue.verified_at = (
                closer.id,
                utc_naive(close_at),
            )
            issue.verification_result = "PASSED"
            dimension = issue.quality_dimension
            issue.verification_method = (
                "DATA_COMPARISON"
                if dimension in {"ACCURACY", "CONSISTENCY"}
                else "TECHNICAL_VALIDATION"
                if dimension == "TIMELINESS"
                else "DATA_QUALITY_CHECK"
            )
            issue.verification_notes = f"The corrected historical population in {record.subject_name} was compared with the authoritative source and checked against the agreed {dimension.lower() if dimension else 'quality'} rule. No remaining exceptions were found; current-period records also passed."
            issue.verification_comments = "Source operations and the consuming analysts reviewed the affected scope and accepted the retained reconciliation."
            correction = scenario(spec, record.quality)[3]
            issue.resolution_summary = f"The transformation was updated to {correction}. The affected historical source-release records in {record.subject_name} were reprocessed and reconciled, and a pre-publication {dimension.lower() if dimension else 'quality'} control now prevents recurrence."
        if spec.outcome == "RISK_ACCEPTED":
            issue.risk_accepted_by = closer.id
            issue.risk_review_at = (record.end + timedelta(days=45)).replace(
                microsecond=0
            )
            issue.risk_acceptance_rationale = f"The Domain Owner accepts the synthetic residual exposure for {record.subject_name} while a documented manual reconciliation supports {BUSINESS_CONTEXT[spec.domain_key][0]}; review is mandatory before the next planning cycle."
        if spec.outcome in {"INVALID", "WITHDRAWN", "RISK_ACCEPTED"}:
            issue.resolution_summary = {
                "INVALID": "Scope review found this synthetic request belonged to a different consumer definition, not a defect in the current entry.",
                "WITHDRAWN": "The reporter withdrew this synthetic concern after the consuming activity no longer needed the proposed scope.",
                "RISK_ACCEPTED": "The Domain Owner approved a temporary manual reconciliation with an explicit future review.",
            }[cast(str, spec.outcome)]
        event(
            db,
            record,
            "VERIFIED_AND_CLOSED"
            if spec.outcome == "REMEDIATED"
            else "RISK_ACCEPTED"
            if spec.outcome == "RISK_ACCEPTED"
            else "CLOSED",
            utc_naive(close_at),
            closer,
            new={
                "status": "CLOSED",
                "outcome": spec.outcome,
                "duplicate_of_id": issue.duplicate_of_id,
            },
            reason=issue.resolution_summary,
        )
    issue.updated_at = max(row.occurred_at for row in record.events)
    # Always send the historical timestamp, even if its Python value was already unchanged.
    with preserve_updated_at(db):
        flag_modified(issue, "updated_at")
        db.flush()


def add_revisions(db: Session, record: SeededIssue) -> None:
    """Replay explicit historical state through the production snapshot serializer."""
    issue = record.issue
    current = DataIssue(
        id=issue.id,
        reference=issue.reference,
        title=issue.title,
        description=issue.description
        if record.plan.status == "NEW"
        else issue.description.split("Triage isolates", 1)[0]
        + "The initial scope still needs to be confirmed by the responsible domain.",
        observed_outcome=issue.observed_outcome,
        expected_state=issue.expected_state,
        business_impact=issue.business_impact,
        category=issue.category,
        quality_dimension=issue.quality_dimension,
        non_quality_issue_type=issue.non_quality_issue_type,
        severity="medium" if issue.severity == "high" else issue.severity,
        priority=issue.priority,
        data_domain_id=issue.data_domain_id,
        reporter_id=issue.reporter_id,
        suggested_assignee_id=issue.suggested_assignee_id,
        origin=issue.origin,
        status="NEW",
        created_at=issue.created_at,
        updated_at=issue.created_at,
    )
    if record.plan.status == "NEW":
        current.severity = issue.severity
    planning = (
        "acceptance_criteria",
        "remediation_approach",
        "responsible_team_name",
        "target_at",
        "has_dependencies",
        "dependency_description",
        "planning_notes",
    )
    verification = (
        "verification_result",
        "verification_method",
        "verification_notes",
        "verification_comments",
        "verified_at",
        "verified_by",
        "resolution_summary",
        "closed_at",
        "closed_by",
        "closure_outcome",
    )
    subjects = list(
        db.scalars(
            select(DataIssueSubject).where(DataIssueSubject.issue_id == issue.id)
        )
    )
    actions: dict[int, DataIssueAction] = {}
    final_actions = {row.id: row for row in record.actions}

    def add_action(source: DataIssueAction) -> None:
        # A stable work identity starts open, without future completion or refined wording.
        values = {
            column.name: getattr(source, column.name)
            for column in DataIssueAction.__table__.columns
            if column.name != "row_version"
        }
        action = DataIssueAction(**values)
        action.status = "TODO"
        action.completed_at = None
        action.completion_summary = None
        action.cancellation_reason = None
        action.updated_at = source.created_at
        if source is record.actions[0]:
            action.title = f"Confirm the source scope for {record.subject_name}"
        if action.title.startswith("Backfill only affected historical"):
            action.title = f"Backfill all {BUSINESS_CONTEXT[record.plan.domain_key][2]}"
        actions[action.id] = action

    parent: DataIssueRevision | None = None
    ordered = sorted(
        record.events,
        key=lambda row: (
            row.occurred_at,
            row.event_type not in {"CREATED", "AUTOMATED_REPORT"},
            row.id,
        ),
    )
    for row in ordered:
        values = row.new_value if isinstance(row.new_value, dict) else {}
        if row.event_type == "TRIAGE_STARTED":
            current.status = "TRIAGE"
        elif row.event_type == "PLANNING_COMPLETED":
            current.status = "PLANNED"
            for field in planning:
                setattr(current, field, getattr(issue, field))
            current.remediation_approach = f"Backfill all affected records in {record.subject_name} and compare the resulting totals."
            current.owner_id = issue.owner_id
            if record.plan.status in {"IN_PROGRESS", "VERIFICATION", "CLOSED"}:
                current.owner_id = next(
                    person.id
                    for person in record.inventory.members
                    if person.id != issue.owner_id
                )
            if issue.target_at is not None:
                current.target_at = issue.target_at - timedelta(
                    days=7 if record.plan.status == "PLANNED" else 14
                )
            for source in record.actions:
                if source.created_at <= row.occurred_at:
                    add_action(source)
        elif row.event_type == "PLANNING_EDITED":
            current.remediation_approach = issue.remediation_approach
            current.target_at = (
                issue.target_at - timedelta(days=7)
                if issue.target_at and record.plan.status != "PLANNED"
                else issue.target_at
            )
            actions[record.actions[0].id].title = record.actions[0].title
        elif row.event_type == "IN_PROGRESS":
            current.status = "IN_PROGRESS"
            current.root_cause = issue.root_cause
        elif row.event_type == "EDITED":
            for field in ("description", "severity", "owner_id", "target_at"):
                if field in values:
                    setattr(current, field, getattr(issue, field))
        elif row.event_type == "BLOCKED":
            current.blocked_reason = issue.blocked_reason
        elif row.event_type == "SUBMITTED_FOR_VERIFICATION":
            current.status = "VERIFICATION"
        elif row.event_type == "VERIFICATION_REJECTED":
            current.status = "IN_PROGRESS"
            current.verification_result = "FAILED"
            current.verification_method = issue.verification_method
            current.verification_notes = row.reason
            current.verified_at = row.occurred_at
            current.verified_by = row.actor_id
        elif row.event_type == "VERIFIED_AND_CLOSED":
            current.status = "CLOSED"
            for field in verification:
                setattr(current, field, getattr(issue, field))
        if row.event_type == "ACTION_ADDED":
            add_action(final_actions[cast(int, values["action_id"])])
        elif row.event_type == "ACTION_CHANGED":
            identity = cast(int, values["action_id"])
            action = actions[identity]
            if "title" in values:
                action.title = final_actions[identity].title
            if "status" in values:
                action.status = cast(str, values["status"])
                if action.status == "DONE":
                    action.completed_at = final_actions[identity].completed_at
                    action.completion_summary = final_actions[
                        identity
                    ].completion_summary
                elif action.status == "CANCELLED":
                    action.cancellation_reason = final_actions[
                        identity
                    ].cancellation_reason
            action.updated_at = row.occurred_at
        current.updated_at = row.occurred_at
        snapshot = snapshot_from_state(
            current,
            {
                "subjects": [
                    item for item in subjects if item.created_at <= row.occurred_at
                ],
                "actions": actions.values(),
                "evidence": [
                    item
                    for item in record.evidence
                    if item.created_at <= row.occurred_at
                ],
                "external_links": [],
            },
        )
        if parent is not None and _business_state(parent.snapshot) == _business_state(
            snapshot
        ):
            continue
        require(
            parent is None or parent.created_at < row.occurred_at,
            f"{record.plan.key}: {row.event_type} after revision {parent.revision_number if parent else 0} must have a strictly later timestamp",
        )
        db.flush()
        revision = DataIssueRevision(
            issue_id=record.issue.id,
            revision_number=parent.revision_number + 1 if parent else 1,
            parent_revision_id=parent.id if parent else None,
            event_id=row.id,
            status=current.status,
            snapshot=snapshot,
            actor_kind=row.actor_kind,
            actor_id=row.actor_id,
            actor_name=row.actor_name,
            change_type=row.event_type,
            reason=row.reason,
            created_at=row.occurred_at,
            updated_at=row.occurred_at,
        )
        db.add(revision)
        db.flush()
        parent = revision
    assert parent is not None
    require(
        _business_state(parent.snapshot) == _business_state(issue_snapshot(db, issue)),
        f"{record.plan.key}: replayed business state does not match the current issue",
    )
    record.issue.current_revision_id = parent.id
    # Linking the imported revision must not replace its historical business timestamp.
    with preserve_updated_at(db):
        flag_modified(record.issue, "updated_at")
        db.flush()


def add_comments(db: Session, record: SeededIssue) -> None:
    """Create real supported catalogue conversations explicitly scoped to the issue reference."""
    count = record.plan.comments
    if not count:
        return
    kind, identity = "data_issue", record.issue.id
    activity, coverage, identifier, meaning, correction, mapping = BUSINESS_CONTEXT[
        record.plan.domain_key
    ]
    opening = f"Regarding {record.issue.reference} on {record.subject_name}: the consumer question concerns {coverage} for {activity}. Please confirm the scope before treating this as a verified defect."
    investigation = f"I compared the agreed definition of {meaning} with the represented {identifier} in {record.subject_name}. The exceptions are concentrated in the previous source-release population, not the current period."
    coordination = f"For {record.issue.reference}, source correction and consumer validation of {mapping} have different action owners. Please keep the accountability for {record.subject_name} with the Domain team."
    repair = f"The correction for {correction} is available in the test environment. The archive backfill for {record.subject_name} still needs source reconciliation before publication."
    final = f"For {record.issue.reference}, the next step is to agree {meaning} and retain the validation evidence for {activity}; the concern remains {record.issue.status.lower().replace('_', ' ')}."
    if record.plan.status == "VERIFICATION":
        final = f"The required actions for {record.subject_name} are complete and the affected-period reconciliation is ready for the domain verifier. Independent review has not yet been signed off."
    elif record.plan.status == "CLOSED":
        final = f"For {record.issue.reference}, the Domain decision is {cast(str, record.plan.outcome).lower().replace('_', ' ')}. {record.issue.resolution_summary}"
    messages = (
        [opening]
        if count == 1
        else [opening, final]
        if count == 2
        else [opening, investigation, final]
        if count == 3
        else [opening, investigation, coordination, repair, final]
    )
    root: Comment | None = None
    for index, body in enumerate(messages):
        actor = (
            record.reporter
            if index == 0
            else record.inventory.verifier
            if index == count - 1 and record.plan.status in {"VERIFICATION", "CLOSED"}
            else record.inventory.members[
                (record.plan.slot + index) % len(record.inventory.members)
            ]
        )
        # Finish prior history before handing the conversation to another participant.
        db.flush()
        comment_service.target(db, actor, kind, identity)
        set_audit_actor(db, actor)
        at = moment(record, 0.04 + index / max(count - 1, 1) * 0.76)
        if index == count - 1 and record.plan.status in {"VERIFICATION", "CLOSED"}:
            decision = (
                record.issue.closed_at
                if record.plan.status == "CLOSED"
                else max(
                    row.occurred_at
                    for row in record.events
                    if row.event_type == "SUBMITTED_FOR_VERIFICATION"
                )
            )
            assert decision is not None
            at = utc_naive(decision + (record.end - decision) / 2)
        row = Comment(
            entity_type=kind,
            entity_id=identity,
            author_id=actor.id,
            parent_id=root.id if root else None,
            body=body,
            created_at=at,
            updated_at=at,
        )
        comment_repository.insert_comment(db, row)
        root = root or row
        record.comments.append(row)


def link_duplicate(db: Session, records: list[SeededIssue]) -> None:
    """Tie the second report to a real older report in its Domain without cycles."""
    for record in records:
        if record.plan.outcome != "DUPLICATE":
            continue
        original = min(
            (
                row
                for row in records
                if row is not record
                and row.issue.data_domain_id == record.issue.data_domain_id
                and row.plan.status != "CLOSED"
            ),
            key=lambda row: row.issue.created_at,
        )
        record.issue.duplicate_of_id = original.issue.id
        record.issue.resolution_summary = f"The same synthetic concern is tracked by {original.issue.reference} on {original.subject_name}; this second report is closed without closing the original investigation."
        record.issue.description += f"\nThe Domain review links this second report to {original.issue.reference}, rather than starting a competing remediation."
        if record.issue.created_at <= original.issue.created_at:
            record.issue.created_at = original.issue.created_at + timedelta(minutes=1)
            for subject in db.scalars(
                select(DataIssueSubject).where(
                    DataIssueSubject.issue_id == record.issue.id
                )
            ):
                subject.created_at = record.issue.created_at
                subject.updated_at = record.issue.created_at


def seal_manifest(db: Session, record: SeededIssue, at: datetime) -> None:
    """Persist provenance and child identities once, leaving future human edits untouched."""
    db.flush()
    event(
        db,
        record,
        MANIFEST_EVENT,
        record.end,
        None,
        new={
            "seed": SEED_MARKER,
            "key": record.plan.key,
            "reference_time": at.isoformat(),
            "lifecycle_version": LIFECYCLE_VERSION,
            "history_end": record.end.isoformat(),
            "comment_ids": [row.id for row in record.comments],
            "action_ids": [row.id for row in record.actions],
            "evidence_ids": [row.id for row in record.evidence],
            "event_ids": [row.id for row in record.events],
            "occurrence_ids": [row.id for row in record.occurrences],
            "condition_ids": [record.condition.id] if record.condition else [],
            "eligible_owner_ids": [person.id for person in record.inventory.members],
            "comment_location": "data_issue",
        },
        reason="Additive synthetic history import; normal references and immutable receipts are preserved",
    )
    db.flush()


def require(condition: bool, message: str) -> None:
    """Make an integrity failure abort the caller's transaction with a useful explanation."""
    if not condition:
        raise RuntimeError(message)


def require_current_generation(
    stored: dict[str, tuple[DataIssueEvent, Manifest]],
) -> None:
    """Never reinterpret incompatible immutable demo histories as a successful upgrade."""
    require(
        all(
            data.get("lifecycle_version") == LIFECYCLE_VERSION
            for _, data in stored.values()
        ),
        "Incompatible Data Issue seed history; provision a freshly migrated isolated development database and reseed prerequisites. Existing issues and human edits were not changed.",
    )


def verify_quality_assessments(db: Session, asset_ids: list[int]) -> None:
    """Validate locked current evidence without silently changing prerequisite assessments."""
    identifiers = sorted(set(asset_ids))
    require(
        lock_quality_assets(db, identifiers) == identifiers,
        "A seeded quality Asset no longer exists",
    )
    db.flush()
    states = load_asset_qualities(db, identifiers, current=True)
    saved = {
        row.asset_id: row
        for row in db.scalars(
            select(DataQualityAssessment)
            .where(
                DataQualityAssessment.asset_id.in_(identifiers),
                DataQualityAssessment.record_status == "current",
            )
            .with_for_update(read=True, of=DataQualityAssessment)
            .execution_options(populate_existing=True)
        )
    }
    for asset_id in identifiers:
        assessment = saved.get(asset_id)
        require(
            assessment is not None
            and all(
                getattr(assessment, field) == getattr(states[asset_id], field)
                for field in ASSESSMENT_FIELDS
            ),
            f"Asset {asset_id}: saved/live Data Quality assessment differs or is missing; run the normal quality seed or explicit assessment reconciliation before seeding issues",
        )


def verify(
    db: Session,
    at: datetime,
    inventory: dict[str, DomainInventory],
    *,
    strict: bool = False,
) -> dict[str, object]:
    """Validate actual stored references and history, then report cohort-only counts."""
    stored = manifests(db)
    require_current_generation(stored)
    validation_end = (
        max(
            datetime.fromisoformat(str(data["history_end"]))
            for _, data in stored.values()
        )
        if strict and stored
        else utc_naive(datetime.now(UTC)) + timedelta(seconds=1)
    )
    plan = build_plan(tuple(item.key for item in DOMAINS))
    require(
        set(stored) == {item.key for item in plan},
        "The demo cohort must contain exactly the distinct manifest keys declared by its plan",
    )
    quality_asset_ids = list(
        db.scalars(
            select(DataIssueQualityCondition.asset_id)
            .join(
                DataIssueQualityOccurrence,
                DataIssueQualityOccurrence.condition_id == DataIssueQualityCondition.id,
            )
            .where(
                DataIssueQualityOccurrence.issue_id.in_(
                    [marker.issue_id for marker, _ in stored.values()]
                )
            )
            .distinct()
        )
    )
    verify_quality_assessments(db, quality_asset_ids)
    issues: list[DataIssue] = []
    subjects_count: Counter[str] = Counter()
    totals: Counter[str] = Counter()
    action_statuses: Counter[str] = Counter()
    passing_observations = 0
    authors: set[int] = set()
    richness: Counter[str] = Counter()
    for spec in plan:
        marker, data = stored[spec.key]
        issue = db.get(DataIssue, marker.issue_id)
        assert issue is not None
        domain = inventory[spec.domain_key]
        revised = data.get("lifecycle_version") == LIFECYCLE_VERSION
        actor = domain.verifier
        issues.append(issue)
        require(
            issue.data_domain_id == domain.domain.id,
            f"{spec.key}: routing Domain changed",
        )
        require(
            issue.created_at <= issue.updated_at
            and (not strict or issue.updated_at <= validation_end),
            f"{spec.key}: incoherent issue timestamps",
        )
        subjects = list(
            db.scalars(
                select(DataIssueSubject).where(DataIssueSubject.issue_id == issue.id)
            )
        )
        primary = [row for row in subjects if row.role == "PRIMARY"]
        require(
            len(primary) == 1, f"{spec.key}: exactly one primary subject is required"
        )
        for row in subjects:
            projected = subject_read(db, actor, row)
            if row.role == "PRIMARY":
                subjects_count[projected.subject_type] += 1
        # Suspending an account does not invalidate its existing assignments or historical attribution.
        member_ids = {person.id for person in domain.members}
        if not strict:
            member_ids.update(
                db.scalars(
                    select(UserDomainResponsibility.user_id).where(
                        UserDomainResponsibility.domain_id == domain.domain.id
                    )
                )
            )
        if issue.owner_id is not None:
            owner = db.get(User, issue.owner_id)
            require(
                owner is not None
                and owner.id in member_ids
                and (not strict or not owner.is_disabled),
                f"{spec.key}: invalid confirmed owner or initial assignment to a disabled account",
            )
            authors.add(issue.owner_id)
        if issue.suggested_assignee_id is not None:
            require(
                issue.suggested_assignee_id in member_ids,
                f"{spec.key}: ineligible assignment suggestion",
            )
        if (
            issue.status not in {"NEW", "TRIAGE", "CLOSED"}
            or issue.closure_outcome == "REMEDIATED"
        ):
            require(
                issue.owner_id is not None
                and bool(issue.acceptance_criteria)
                and issue.category is not None,
                f"{spec.key}: accepted stage lacks accountable ownership, classification or acceptance criteria",
            )
        if issue.owner_id is None:
            require(
                issue.status in {"NEW", "TRIAGE"},
                f"{spec.key}: unassigned issue bypasses owner-required planning",
            )
        actions = list(
            db.scalars(
                select(DataIssueAction).where(DataIssueAction.issue_id == issue.id)
            )
        )
        evidence = list(
            db.scalars(
                select(DataIssueEvidence).where(DataIssueEvidence.issue_id == issue.id)
            )
        )
        events = list(
            db.scalars(
                select(DataIssueEvent).where(DataIssueEvent.issue_id == issue.id)
            )
        )
        occurrences = list(
            db.scalars(
                select(DataIssueQualityOccurrence).where(
                    DataIssueQualityOccurrence.issue_id == issue.id
                )
            )
        )
        comments = [
            db.get(Comment, identity) for identity in manifest_ids(data, "comment_ids")
        ]
        for comment in comments:
            require(
                comment is not None, f"{spec.key}: manifest comment no longer exists"
            )
            assert comment is not None
            require(
                issue.created_at
                <= comment.created_at
                <= comment.updated_at
                <= validation_end,
                f"{spec.key}: comment timestamp outside its issue timeline",
            )
            require(
                comment.entity_type in COMMENTABLE_ENTITY_TYPES
                and comment.author_id in member_ids,
                f"{spec.key}: invalid comment target or author",
            )
            author = db.get(User, comment.author_id)
            assert author is not None
            comment_service.target(
                db,
                actor if author.is_disabled else author,
                comment.entity_type,
                comment.entity_id,
            )
            require(
                comment.entity_type == "data_issue"
                and comment.entity_id == issue.id
                or any(
                    getattr(row, f"{comment.entity_type}_id", None) == comment.entity_id
                    for row in subjects
                ),
                f"{spec.key}: comment target is not linked to this issue",
            )
            if comment.parent_id:
                parent = db.get(Comment, comment.parent_id)
                require(
                    parent is not None
                    and parent.entity_type == comment.entity_type
                    and parent.entity_id == comment.entity_id
                    and parent.created_at <= comment.created_at,
                    f"{spec.key}: inconsistent comment thread",
                )
        action_statuses.update(action.status for action in actions)
        for action in actions:
            require(
                action.assigned_to_id in member_ids
                and issue.created_at
                <= action.created_at
                <= action.updated_at
                <= validation_end,
                f"{spec.key}: invalid action assignment or chronology",
            )
            if action.status == "DONE":
                require(
                    bool(action.completion_summary)
                    and action.completed_at is not None
                    and action.created_at <= action.completed_at <= validation_end,
                    f"{spec.key}: completed action lacks a dated outcome",
                )
            if action.status == "CANCELLED":
                require(
                    bool(action.cancellation_reason),
                    f"{spec.key}: cancelled action lacks a reason",
                )
            if (
                issue.closure_outcome == "REMEDIATED"
                or issue.status == "VERIFICATION"
                and not revised
            ):
                require(
                    action.status in {"DONE", "CANCELLED"},
                    f"{spec.key}: unfinished work submitted for verification",
                )
        term_subjects = {
            row.business_term_id for row in subjects if row.business_term_id is not None
        }
        asset_subjects = {row.asset_id for row in subjects if row.asset_id is not None}
        for row in evidence:
            require(
                issue.created_at <= row.created_at <= validation_end,
                f"{spec.key}: evidence outside historical window",
            )
            if row.business_term_revision_id is not None:
                revision = db.get(BusinessTermRevision, row.business_term_revision_id)
                require(
                    revision is not None
                    and revision.business_term_id in term_subjects
                    and revision.created_at <= row.created_at,
                    f"{spec.key}: evidence does not reference an existing linked Term revision",
                )
            if row.result_id is not None:
                observation = db.get(DataQualityResult, row.result_id)
                check = (
                    db.get(DataQualityCheck, observation.check_id)
                    if observation
                    else None
                )
                require(
                    observation is not None
                    and check is not None
                    and check.asset_id in asset_subjects
                    and observation.executed_at <= row.created_at,
                    f"{spec.key}: invalid retained DQ evidence",
                )
                if row.evidence_type == "VERIFICATION":
                    require(
                        observation is not None and observation.outcome == "pass",
                        f"{spec.key}: a failing observation cannot be passing verification evidence",
                    )
        formal = [
            row
            for row in evidence
            if row.evidence_type == "VERIFICATION"
            and (row.result_id is not None or row.business_term_revision_id is not None)
        ]
        if issue.closure_outcome == "REMEDIATED" or (
            issue.status == "VERIFICATION" and not revised
        ):
            require(
                bool(formal) and bool(issue.resolution_summary),
                f"{spec.key}: verification requires retained supporting evidence and a resolution",
            )
        if issue.status == "CLOSED":
            closer = db.get(User, issue.closed_by) if issue.closed_by else None
            require(
                closer is not None
                and issue.closed_at is not None
                and issue.created_at <= issue.closed_at <= validation_end
                and bool(issue.closure_outcome),
                f"{spec.key}: incomplete closure decision",
            )
            if issue.closure_outcome == "REMEDIATED":
                verifier = (
                    db.get(User, issue.verified_by) if issue.verified_by else None
                )
                require(
                    verifier is not None
                    and permissions(db, verifier, issue)[DataIssuePermission.VERIFY]
                    and issue.verified_at is not None
                    and max(row.created_at for row in formal)
                    <= issue.verified_at
                    <= cast(datetime, issue.closed_at),
                    f"{spec.key}: verification authority or chronology is invalid",
                )
            if issue.closure_outcome == "RISK_ACCEPTED":
                approver = (
                    db.get(User, issue.risk_accepted_by)
                    if issue.risk_accepted_by
                    else None
                )
                require(
                    approver is not None
                    and permissions(db, approver, issue)[DataIssuePermission.RISK]
                    and bool(issue.risk_acceptance_rationale)
                    and issue.risk_review_at is not None
                    and issue.risk_review_at > at,
                    f"{spec.key}: incomplete authorised risk decision",
                )
            if issue.closure_outcome == "DUPLICATE":
                seen = {issue.id}
                other = (
                    db.get(DataIssue, issue.duplicate_of_id)
                    if issue.duplicate_of_id
                    else None
                )
                require(other is not None, f"{spec.key}: missing duplicate target")
                while other is not None:
                    require(other.id not in seen, f"{spec.key}: duplicate cycle")
                    seen.add(other.id)
                    other = (
                        db.get(DataIssue, other.duplicate_of_id)
                        if other.duplicate_of_id
                        else None
                    )
        else:
            require(
                issue.closed_by is None
                and issue.closed_at is None
                and issue.closure_outcome is None,
                f"{spec.key}: open issue contains a closure",
            )
        revisions = list(
            db.scalars(
                select(DataIssueRevision)
                .where(DataIssueRevision.issue_id == issue.id)
                .order_by(DataIssueRevision.revision_number)
            )
        )
        revision_values: list[dict[str, object]] = []
        for revision in revisions:
            require(
                isinstance(revision.snapshot, dict),
                f"{spec.key}: invalid revision snapshot",
            )
            revision_values.append(cast(dict[str, object], revision.snapshot))
        richness["planning_data"] += bool(issue.remediation_approach)
        richness["issues_with_actions"] += bool(actions)
        richness["in_progress_activity"] += any(
            row.event_type == "IN_PROGRESS" for row in events
        )
        richness["verification_context"] += (
            issue.status in {"VERIFICATION", "CLOSED"}
            and bool(issue.expected_state)
            and bool(actions)
        )
        richness["resolution_summaries"] += bool(issue.resolution_summary)
        richness["linked_history"] += bool(revisions)
        richness["meaningful_version_differences"] += any(
            older.get("description") != newer.get("description")
            or older.get("owner_id") != newer.get("owner_id")
            or older.get("target_at") != newer.get("target_at")
            for older, newer in zip(revision_values, revision_values[1:], strict=False)
        )
        richness["failed_verification_retry"] += issue.status == "CLOSED" and any(
            row.get("verification_result") == "FAILED" for row in revision_values
        )
        if revised:
            require(
                bool(issue.observed_outcome) and issue.quality_dimension is not None,
                f"{spec.key}: missing report outcome or quality classification",
            )
            if issue.status in {"NEW", "TRIAGE"}:
                require(
                    not actions
                    and not issue.remediation_approach
                    and issue.target_at is None,
                    f"{spec.key}: early stage has later planning information",
                )
            else:
                require(
                    bool(issue.remediation_approach)
                    and issue.has_dependencies is not None
                    and issue.target_at is not None
                    and bool(actions),
                    f"{spec.key}: incomplete remediation plan",
                )
            if issue.status != "CLOSED":
                require(
                    issue.resolution_summary is None
                    and issue.verified_at is None
                    and issue.verified_by is None,
                    f"{spec.key}: unresolved issue has a final resolution",
                )
            else:
                require(
                    issue.verification_result == "PASSED"
                    and bool(issue.verification_method)
                    and bool(issue.verification_notes)
                    and bool(issue.resolution_summary),
                    f"{spec.key}: closed issue lacks a successful final review",
                )
            require(
                bool(revisions)
                and revisions[0].status == "NEW"
                and issue.current_revision_id == revisions[-1].id
                and revisions[-1].status == issue.status,
                f"{spec.key}: incomplete current revision chain",
            )
            require(
                [row.revision_number for row in revisions]
                == list(range(1, len(revisions) + 1)),
                f"{spec.key}: revision numbers must be contiguous from one",
            )
            require(
                _business_state(revisions[-1].snapshot)
                == _business_state(issue_snapshot(db, issue)),
                f"{spec.key}: current revision does not match the persisted business state",
            )
            for previous, revision in zip(
                [None, *revisions[:-1]], revisions, strict=True
            ):
                linked = db.get(DataIssueEvent, revision.event_id)
                require(
                    linked is not None
                    and linked.issue_id == issue.id
                    and linked.occurred_at == revision.created_at
                    and revision.parent_revision_id
                    == (previous.id if previous else None)
                    and (previous is None or previous.created_at < revision.created_at),
                    f"{spec.key}: invalid historical revision linkage or chronology",
                )
                require(
                    previous is None
                    or _business_state(previous.snapshot)
                    != _business_state(revision.snapshot),
                    f"{spec.key}: revision {revision.revision_number} is not a meaningful business change",
                )
        for row in events:
            require(
                row.issue_reference == issue.reference
                and issue.created_at <= row.occurred_at <= validation_end,
                f"{spec.key}: event identity or chronology is inconsistent",
            )
            require(
                row.actor_kind == "system"
                and row.actor_id is None
                or row.actor_kind == "user"
                and db.get(User, row.actor_id) is not None,
                f"{spec.key}: event actor does not resolve",
            )
        if issue.origin == "DQ_MONITORING":
            require(
                issue.category == "QUALITY"
                and issue.reporter_id is None
                and len(occurrences) >= 2,
                f"{spec.key}: monitoring issue lacks repeated quality observations",
            )
            failures = 0
            for occurrence in occurrences:
                condition = db.get(DataIssueQualityCondition, occurrence.condition_id)
                observation = db.get(DataQualityResult, occurrence.result_id)
                require(
                    condition is not None and observation is not None,
                    f"{spec.key}: missing condition or observation",
                )
                assert condition is not None and observation is not None
                fingerprint, canonical = quality_fingerprint(
                    condition.check_id,
                    condition.asset_id,
                    json.loads(condition.scope_json),
                )
                require(
                    condition.fingerprint == fingerprint
                    and canonical == condition.scope_json
                    and observation.check_id == condition.check_id
                    and condition.asset_id in asset_subjects
                    and occurrence.detected_at == observation.executed_at,
                    f"{spec.key}: inconsistent DQ condition fingerprint or occurrence",
                )
                failures += observation.outcome in {"fail", "error"}
                passing_observations += observation.outcome == "pass"
            require(
                failures >= 2,
                f"{spec.key}: automated issue must group at least two genuinely failing observations",
            )
        else:
            require(
                issue.reporter_id in member_ids,
                f"{spec.key}: reporter must be an existing Domain participant",
            )
        totals.update(
            {
                "actions": len(actions),
                "comments": len(comments),
                "evidence": len(evidence),
                "events": len(events),
                "dq_occurrences": len(occurrences),
            }
        )
        for field, model, rows in (
            ("action_ids", DataIssueAction, actions),
            ("evidence_ids", DataIssueEvidence, evidence),
            ("event_ids", DataIssueEvent, events),
            ("occurrence_ids", DataIssueQualityOccurrence, occurrences),
        ):
            actual = {row.id for row in rows}
            require(
                set(manifest_ids(data, field)) <= actual,
                f"{spec.key}: retained {model.__tablename__} identities are missing",
            )
        require(
            db.scalar(
                select(AuditRecord.id).where(
                    AuditRecord.object_type == "data_issue",
                    AuditRecord.object_id == str(issue.id),
                )
            )
            is not None,
            f"{spec.key}: missing actual import audit receipt",
        )
    names = {item.domain.id: item.domain.name for item in inventory.values()}
    domains = Counter(names[issue.data_domain_id] for issue in issues)
    status = Counter(issue.status for issue in issues)
    categories = Counter(issue.category for issue in issues)
    severity = Counter(issue.severity for issue in issues)
    outcomes = Counter(
        issue.closure_outcome for issue in issues if issue.closure_outcome
    )
    if strict:
        require(
            status == EXPECTED_STATUS
            and categories == EXPECTED_CATEGORY
            and severity == EXPECTED_SEVERITY
            and outcomes == EXPECTED_OUTCOME
            and subjects_count == EXPECTED_SUBJECT,
            "Fresh seed composition does not match its declared plan",
        )
    opened = [issue for issue in issues if issue.status != "CLOSED"]
    dates = {
        "overdue": sum(
            issue.target_at is not None and issue.target_at < at for issue in opened
        ),
        "future_target": sum(
            issue.target_at is not None and issue.target_at >= at for issue in opened
        ),
        "no_target": sum(issue.target_at is None for issue in opened),
    }
    assigned = sum(issue.owner_id is not None for issue in issues)
    suggested = sum(
        issue.owner_id is None and issue.suggested_assignee_id is not None
        for issue in issues
    )
    if strict:
        require(
            assigned == sum(item.assigned for item in plan)
            and suggested == sum(item.suggested for item in plan)
            and dates["no_target"] == sum(item.target == "none" for item in plan),
            "Fresh seed ownership or target-date composition drifted",
        )
        require(
            totals["actions"] == sum(item.actions + int(item.retry) for item in plan)
            and totals["comments"] == sum(item.comments for item in plan),
            "Fresh action or discussion counts drifted",
        )
    return {
        "seed": SEED_MARKER,
        "reference_time": at.isoformat() + "Z",
        "total_issues": len(issues),
        "per_domain": dict(sorted(domains.items())),
        "primary_subjects": dict(subjects_count),
        "categories": dict(categories),
        "statuses": dict(status),
        "severities": dict(severity),
        "closed_outcomes": dict(outcomes),
        "priorities": dict(Counter(issue.priority for issue in issues)),
        "action_statuses": dict(action_statuses),
        "passing_dq_occurrences": passing_observations,
        "assigned": assigned,
        "unassigned": len(issues) - assigned,
        "suggested_only": suggested,
        "unique_confirmed_owners": len(authors),
        "blocked_open": sum(bool(issue.blocked_reason) for issue in opened),
        "automated_origin": sum(issue.origin == "DQ_MONITORING" for issue in issues),
        "open_target_dates": dates,
        "lifecycle_richness": dict(richness),
        **dict(totals),
        "supporting_catalogue_or_dq_records_created": 0,
        "deviations": DEVIATIONS,
        "integrity": "PASS",
        "existing_seed_rows_preserved": True,
        "quality_assessments_checked": len(set(quality_asset_ids)),
    }


def seed(
    db: Session, *, reference: datetime | None = None, dry_run: bool = False
) -> dict[str, object]:
    """Stage one atomic cohort; the caller owns commit, rollback and cross-process serialization."""
    found = manifests(db)
    require_current_generation(found)
    at = reference_time(found, reference)
    plan = build_plan(tuple(item.key for item in DOMAINS))
    require(
        set(found) <= {item.key for item in plan},
        "Unrecognised keys in this seed namespace",
    )
    inventory = preflight(db, at, plan)
    quality_counts = Counter(spec.domain_key for spec in plan if spec.automated)
    verify_quality_assessments(
        db,
        [
            history.asset.id
            for key, item in inventory.items()
            for history in item.quality[: quality_counts[key]]
        ],
    )
    if dry_run:
        return {
            "dry_run": True,
            "database": engine.url.database,
            "reference_time": at.isoformat() + "Z",
            "inventory": inventory_report(inventory),
            "would_create": len(plan) - len(found),
            "would_preserve": len(found),
            "planned_issues": len(plan),
            "planned_actions": sum(item.actions + int(item.retry) for item in plan),
            "planned_comments": sum(item.comments for item in plan),
            "planned_statuses": EXPECTED_STATUS,
            "planned_categories": EXPECTED_CATEGORY,
            "planned_subjects": EXPECTED_SUBJECT,
            "deviations": DEVIATIONS,
            "supporting_records_required": 0,
        }
    baseline_keys = {
        item.key for item in plan if item.domain_key in BASELINE_DOMAIN_KEYS
    }
    if found and set(found) not in (baseline_keys, {item.key for item in plan}):
        raise RuntimeError(
            "Partial cohort detected; restore the original atomic seed rather than adding a second history"
        )
    before = snapshot(db)
    records: list[SeededIssue] = []
    quality_slot: Counter[str] = Counter()
    for spec in plan:
        history = None
        if spec.automated:
            history = inventory[spec.domain_key].quality[quality_slot[spec.domain_key]]
            quality_slot[spec.domain_key] += 1
        if spec.key in found:
            continue
        records.append(create_record(db, spec, inventory[spec.domain_key], at, history))
    link_duplicate(db, records)
    for record in records:
        # Duplicate links and prior issue history must be audited before switching reporters.
        db.flush()
        set_audit_actor(db, record.reporter)
        add_quality(db, record)
        add_actions(db, record)
        latest = add_evidence(db, record)
        add_lifecycle(db, record, latest)
        add_revisions(db, record)
        add_comments(db, record)
        seal_manifest(db, record, at)
    db.flush()
    report = verify(db, at, inventory, strict=bool(records) and not found)
    assert_preserved(before, snapshot(db))
    report.update(
        {
            "created": len(records),
            "preserved": len(found),
            "inventory": inventory_report(inventory),
            "unrelated_existing_rows_verified": sum(
                len(rows) for rows in before.values()
            ),
        }
    )
    return report


def verify_api(db: Session) -> dict[str, object]:
    """Exercise the real FastAPI projections without starting workers or making outbound requests."""
    from fastapi.testclient import TestClient
    from httpx2 import Response

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.core.http_retry import read_with_retry_after
    from app.main import app

    stored = manifests(db)
    require_current_generation(stored)
    at = reference_time(stored, None)
    plan = build_plan(tuple(item.key for item in DOMAINS))
    inventory = preflight(db, at, plan)
    actor = [next(iter(inventory.values())).verifier]
    overrides = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor[0]
    checked_domains = checked_owners = checked_reporters = 0
    disabled_owners = disabled_reporters = 0
    checked_stages = checked_histories = 0
    revised_ids = {
        marker.issue_id
        for marker, data in stored.values()
        if data.get("lifecycle_version") == LIFECYCLE_VERSION
    }
    try:
        # No lifespan context: these in-process reads do not launch workers, notify people or contact connectors.
        client = TestClient(app)

        def read(path: str, *, params: dict[str, int | str] | None = None) -> Response:
            # Large offline verification cohorts must obey the same global HTTP budget as real consumers.
            return read_with_retry_after(lambda: client.get(path, params=params))

        for item in inventory.values():
            actor[0] = item.verifier
            expected = {
                event.issue_id
                for event, _ in stored.values()
                if cast(DataIssue, db.get(DataIssue, event.issue_id)).data_domain_id
                == item.domain.id
            }
            visible: set[int] = set()
            offset = 0
            total = 1
            while offset < total:
                response = read(
                    "/data-issues",
                    params={
                        "data_domain_id": item.domain.id,
                        "offset": offset,
                        "limit": 2,
                    },
                )
                require(
                    response.status_code == 200,
                    f"Domain API returned {response.status_code}",
                )
                body = response.json()
                total = body["total"]
                visible.update(row["id"] for row in body["items"])
                offset += 2
                require(
                    offset <= 10000,
                    "API verification exceeded its bounded demo pagination budget",
                )
            require(
                expected <= visible,
                f"{item.domain.name}: seeded records are missing from real paginated APIs",
            )
            response = read(
                "/data-issues/summary", params={"data_domain_id": item.domain.id}
            )
            require(
                response.status_code == 200 and response.json()["total"] == total,
                f"{item.domain.name}: summary/list totals differ",
            )
            for identity in sorted(expected):
                issue = db.get(DataIssue, identity)
                assert issue is not None
                response = read(f"/data-issues/{identity}")
                require(
                    response.status_code == 200
                    and response.json()["primary_subject"] is not None,
                    "Read API did not preserve the issue subject",
                )
                if identity in revised_ids:
                    lifecycle = (
                        "NEW",
                        "TRIAGE",
                        "PLANNED",
                        "IN_PROGRESS",
                        "VERIFICATION",
                        "CLOSED",
                    )
                    for stage in lifecycle[: lifecycle.index(issue.status)]:
                        response = read(f"/data-issues/{identity}/lifecycle/{stage}")
                        require(
                            response.status_code == 200
                            and response.json()["history"] is not None,
                            f"{issue.reference}: historical {stage} snapshot is unavailable",
                        )
                        checked_stages += 1
                    response = read(f"/data-issues/{identity}/revisions")
                    require(
                        response.status_code == 200 and bool(response.json()),
                        f"{issue.reference}: revision list is unavailable",
                    )
                    for revision in response.json()[:2]:
                        details_response = read(
                            f"/data-issues/{identity}/revisions/{revision['id']}"
                        )
                        require(
                            details_response.status_code == 200
                            and details_response.json()["current_version"]["id"]
                            == revision["id"],
                            f"{issue.reference}: historical comparison selected the wrong revision",
                        )
                        checked_histories += 1
                if issue.owner_id is not None:
                    actor[0] = cast(User, db.get(User, issue.owner_id))
                    if actor[0].is_disabled:
                        disabled_owners += 1
                    else:
                        response = read(
                            "/data-issues",
                            params={
                                "owner_id": issue.owner_id,
                                "search": issue.reference,
                            },
                        )
                        require(
                            response.status_code == 200
                            and any(
                                row["id"] == identity
                                for row in response.json()["items"]
                            ),
                            "Confirmed-owner view omitted a seeded assignment",
                        )
                        checked_owners += 1
                if issue.reporter_id is not None:
                    actor[0] = cast(User, db.get(User, issue.reporter_id))
                    if actor[0].is_disabled:
                        disabled_reporters += 1
                    else:
                        response = read(
                            "/data-issues",
                            params={
                                "reported_by_me": "true",
                                "search": issue.reference,
                            },
                        )
                        require(
                            response.status_code == 200
                            and any(
                                row["id"] == identity
                                for row in response.json()["items"]
                            ),
                            "Reporter view omitted a seeded report",
                        )
                        checked_reporters += 1
                actor[0] = item.verifier
            checked_domains += 1
        client.close()
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(overrides)
    return {
        "status": "PASS",
        "domain_filters_summaries_and_pagination": checked_domains,
        "issue_details": len(stored),
        "confirmed_owner_views": checked_owners,
        "reporter_views": checked_reporters,
        "disabled_owner_views_not_exercised": disabled_owners,
        "disabled_reporter_views_not_exercised": disabled_reporters,
        "historical_stage_views": checked_stages,
        "history_comparisons": checked_histories,
        "totals_include_preexisting_visible_issues": True,
    }


def run_seed(
    *,
    database_name: str,
    reference: datetime | None = None,
    dry_run: bool = False,
    verify_only: bool = False,
    check_api: bool = True,
) -> dict[str, object]:
    """Keep the connection-scoped lock until commit; never race a second cohort import."""
    require(
        application_environment() != "PRODUCTION",
        "Data Issue demo seed cannot run in production",
    )
    require(
        bool(database_name) and database_name == engine.url.database,
        "The acknowledged database must match DB_NAME",
    )
    require_current_revision()
    with engine.connect() as connection:
        lock_name = f"data-issue-demo:{database_name}"[:64]
        lock = AdvisoryLock.acquire(connection, lock_name)
        # A session-scoped fence survives this transaction boundary on the same physical connection.
        connection.commit()
        if lock is None:
            raise RuntimeError(
                "Another Data Issue seed owns the database lock; try again after it finishes"
            )
        try:
            with Session(
                bind=connection, autoflush=False, expire_on_commit=False
            ) as db:
                with db.begin():
                    if verify_only:
                        found = manifests(db)
                        at = reference_time(found, reference)
                        inventory = preflight(
                            db, at, build_plan(tuple(item.key for item in DOMAINS))
                        )
                        report = verify(db, at, inventory)
                    else:
                        report = seed(db, reference=reference, dry_run=dry_run)
                    # Check the fenced backend before committing; a replacement connection cannot own this import.
                    require(lock.owned(), "The Data Issue seed database lock was lost")
                if check_api and not dry_run:
                    try:
                        report["api_verification"] = verify_api(db)
                    except Exception as error:
                        raise RuntimeError(
                            "The cohort is persisted, but API verification failed; run --verify-only after resolving the API error. "
                            + str(error)
                        ) from error
            return report
        finally:
            # Clear any failed seed or verification transaction before checking and explicitly releasing the fence.
            connection.rollback()
            lock.release()
            connection.commit()


def main() -> None:
    """Require an explicit development database acknowledgement and opt-in before writes."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-name", required=True)
    parser.add_argument(
        "--reference-time",
        help="timezone-aware ISO timestamp; reruns retain the stored reference",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--confirm", action="store_true")
    mode.add_argument("--verify-only", action="store_true")
    parser.add_argument(
        "--skip-api-check",
        action="store_true",
        help="verify stored invariants but explicitly skip FastAPI projection checks",
    )
    args = parser.parse_args()
    try:
        requested = (
            datetime.fromisoformat(args.reference_time) if args.reference_time else None
        )
        if requested is not None and requested.tzinfo is None:
            parser.error("--reference-time must include a timezone, for example +00:00")
        report = run_seed(
            database_name=args.database_name,
            reference=requested,
            dry_run=args.dry_run or not (args.confirm or args.verify_only),
            verify_only=args.verify_only,
            check_api=not args.skip_api_check,
        )
    except SQLAlchemyError:
        raise SystemExit(
            "Data Issue database operation failed. Run --verify-only to establish the transaction outcome before retrying; no existing records are refreshed by this seed."
        ) from None
    except (ValueError, RuntimeError) as error:
        raise SystemExit(f"Data Issue seed stopped: {error}") from None
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
