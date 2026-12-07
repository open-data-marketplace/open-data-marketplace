"""Administrator investigations reuse retained evidence, never scan protected JSON."""

import base64
import csv
import hashlib
import hmac
import io
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy import String, and_, case, cast, func, literal, or_, select, union
from sqlalchemy.orm import Session

from app.audit.explorer_schemas import (
    AuditExplorerEntry,
    AuditExplorerPage,
    AuditSearch,
    AuditStatistics,
    AuditSubjectLink,
    AuditSubjectOption,
)
from app.audit.model import AuditRecord as R
from app.audit.model import AuditRecordSubject as S
from app.audit.policy import (
    SENSITIVE_NAME_PATTERN,
    FieldPolicy,
    UnregisteredAuditModelError,
    resolve_field_policy,
)
from app.audit.query import audit_projection
from app.audit.schemas import AuditLogEntry
from app.audit.vocabulary import AUDIT_SUBJECT_TYPES, AuditSubjectType
from app.authorization.policy import require_admin
from app.core.config import encryption_key
from app.core.database.base import Base
from app.users.model import User

# Root tables only: a child's physical ID must never become a logical subject ID.
SUBJECTS: dict[AuditSubjectType, tuple[str, str, str | None]] = {
    "user": ("Users", "users", "username"),
    "data_domain": ("Data Domains", "domain", "name"),
    "application_domain": ("Application Domains", "application_domain", "name"),
    "data_product": ("Data Products", "data_product", "name"),
    "use_case": ("Use Cases", "use_case", "name"),
    "data_use_contract": ("Data Use Contracts", "data_use_contract", None),
    "business_term": ("Business Terms", "business_term", "name"),
    "glossary": ("Glossaries", "glossary", "name"),
    "data_asset": ("Data Assets", "asset", "name"),
    "critical_data_element": ("Critical Data Elements", "critical_data_elements", None),
    "data_issue": ("Data Issues", "data_issue", "reference"),
    "data_quality": ("Data Quality", "data_quality_check", "name"),
    "classification": ("Classifications", "classifications", "name"),
    "tag": ("Tags", "tags", "name"),
}
MAX_SEARCH_CANDIDATES = 10_000
MAX_EXPORT = 5_000


def subject_options(actor: User) -> list[AuditSubjectOption]:
    # Discovery is governed by the same administrator rule as historical values.
    require_admin(actor)
    return [
        AuditSubjectOption(value=kind, label=SUBJECTS[kind][0])
        for kind in AUDIT_SUBJECT_TYPES
    ]


def canonical_columns():
    # Incomplete legacy receipts are classified only when their root table is unambiguous.
    legacy_type = case(
        *[
            (R.object_type == table, literal(kind))
            for kind, (_, table, _) in SUBJECTS.items()
        ]
    )
    kind = func.coalesce(R.subject_type, legacy_type)
    identity = case(
        (R.subject_type.is_not(None), R.subject_id),
        (legacy_type.is_not(None), R.object_id),
    )
    return kind, identity


def actor_identity():
    # Numeric legacy IDs and stable process identities count as typed, independent actors.
    return func.coalesce(
        R.actor_id,
        cast(R.user_id, String),
        cast(R.agent_id, String),
        cast(R.application_id, String),
    )


class Snapshot(BaseModel):
    # Signed navigation binds the administrator, filters, period and insertion ceiling.
    user: int
    filters: str
    ceiling: int
    start: datetime
    end: datetime
    expires: datetime
    before_time: datetime | None = None
    before_id: int | None = None


def fingerprint(filters: AuditSearch) -> str:
    # Cursor reuse with different criteria must fail rather than silently mix investigations.
    return hashlib.sha256(filters.model_dump_json().encode()).hexdigest()


def sign_snapshot(snapshot: Snapshot) -> str:
    # Domain-separate these signatures from session cookies even though both use the configured key.
    payload = base64.urlsafe_b64encode(snapshot.model_dump_json().encode()).decode()
    signature = hmac.new(
        encryption_key().get_secret_value().encode(),
        f"audit-explorer:{payload}".encode(),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}.{signature}"


def read_snapshot(
    db: Session, actor: User, filters: AuditSearch, token: str | None
) -> Snapshot:
    # Every service checks authorization before reading either history or cursor state.
    require_admin(actor)
    now = datetime.now(UTC)
    if token:
        try:
            payload, signature = token.split(".")
            candidate = Snapshot.model_validate_json(base64.urlsafe_b64decode(payload))
            expected = sign_snapshot(candidate).rsplit(".", 1)[1]
            if (
                not hmac.compare_digest(signature, expected)
                or candidate.user != actor.id
                or candidate.filters != fingerprint(filters)
                or candidate.expires <= now
            ):
                raise ValueError("Invalid snapshot")
            return candidate
        except (ValueError, ValidationError, UnicodeError):
            raise HTTPException(
                422, "Invalid or expired audit cursor; refresh the search"
            ) from None
    end = filters.date_to or now
    return Snapshot(
        user=actor.id,
        filters=fingerprint(filters),
        ceiling=db.scalar(select(func.max(R.id))) or 0,
        start=filters.date_from or end - timedelta(days=30),
        end=end,
        expires=now + timedelta(hours=1),
    )


def base_conditions(filters: AuditSearch, snapshot: Snapshot):
    # Historical snapshots, not current domain ownership, determine domain matches.
    kind, identity = canonical_columns()
    conditions = [
        R.id <= snapshot.ceiling,
        R.timestamp >= snapshot.start.replace(tzinfo=None),
        R.timestamp < snapshot.end.replace(tzinfo=None),
    ]
    for value, column in [
        (filters.actor_kind, R.actor_kind),
        (filters.operation, R.operation),
        (filters.source, R.source),
        (filters.outcome, R.outcome),
        (filters.data_domain_id, R.data_domain_id),
        (filters.application_domain_id, R.application_domain_id),
    ]:
        if value is not None:
            conditions.append(column == value)
    if filters.actor_id is not None:
        conditions.append(actor_identity() == filters.actor_id)
    if filters.subject_type:
        primary = [R.subject_type == filters.subject_type]
        legacy = [
            R.subject_type.is_(None),
            R.object_type == SUBJECTS[filters.subject_type][1],
        ]
        linked = [S.audit_record_id == R.id, S.subject_type == filters.subject_type]
        if filters.subject_id:
            primary.append(R.subject_id == filters.subject_id)
            legacy.append(R.object_id == filters.subject_id)
            linked.append(S.subject_id == filters.subject_id)
        conditions.append(
            or_(
                and_(*primary),
                and_(*legacy),
                select(S.id).where(*linked).correlate(R).exists(),
            )
        )
    return conditions


def subject_names(
    db: Session, identities: set[tuple[str, str]]
) -> dict[tuple[str, str], str]:
    # Look up only the finite IDs on this page or in the bounded text-search candidate set.
    names: dict[tuple[str, str], str] = {}
    for kind, (_, table_name, field) in SUBJECTS.items():
        ids = [
            int(identity)
            for subject, identity in identities
            if subject == kind
            and identity.isascii()
            and identity.isdecimal()
            and len(identity) <= 10
        ]
        if not ids or field is None:
            continue
        table = Base.metadata.tables[table_name]
        for identity, name in db.execute(
            select(table.c.id, table.c[field]).where(table.c.id.in_(ids))
        ):
            if name:
                names[(kind, str(identity))] = str(name)
    return names


def filtered_conditions(db: Session, filters: AuditSearch, snapshot: Snapshot):
    # Free text is bounded independently of page size and never searches JSON or descriptions.
    conditions = base_conditions(filters, snapshot)
    term = filters.q.strip()
    if not term:
        return conditions
    # Exact receipt/subject identifiers bypass bounded name discovery and use ordinary indexed reads.
    if term.isascii() and term.isdecimal() and len(term) <= 10:
        kind, identity = canonical_columns()
        linked_id = (
            select(S.id)
            .where(S.audit_record_id == R.id, S.subject_id == term)
            .correlate(R)
            .exists()
        )
        conditions.append(
            or_(
                R.id == int(term),
                R.object_id == term,
                identity == term,
                actor_identity() == term,
                linked_id,
            )
        )
        return conditions
    try:
        event_uuid = str(UUID(term))
    except ValueError:
        pass
    else:
        conditions.append(R.event_id == event_uuid)
        return conditions
    candidates = db.execute(
        select(R.id, *canonical_columns(), R.actor_kind, actor_identity())
        .where(*conditions)
        .limit(MAX_SEARCH_CANDIDATES + 1)
    ).all()
    if len(candidates) > MAX_SEARCH_CANDIDATES:
        raise HTTPException(
            422,
            "Too many events for name search. Narrow the date, subject or domain filters.",
        )
    ids = [row[0] for row in candidates]
    identities = {
        (str(row[1]), str(row[2])) for row in candidates if row[1] is not None
    }
    # Include related names as well as primary names without multiplying the result rows.
    links = (
        db.execute(
            select(S.audit_record_id, S.subject_type, S.subject_id).where(
                S.audit_record_id.in_(ids)
            )
        ).all()
        if ids
        else []
    )
    identities.update((row[1], row[2]) for row in links)
    names = subject_names(db, identities)
    matching_subjects = {
        identity
        for identity, name in names.items()
        if term.casefold() in name.casefold()
    }
    matching_ids = {
        row[0]
        for row in candidates
        if (str(row[1]), str(row[2])) in matching_subjects
        or str(row[2]) == term
        or str(row[4]) == term
    }
    matching_ids.update(
        row[0]
        for row in links
        if (row[1], row[2]) in matching_subjects or row[2] == term
    )
    # Existing typed actor projection provides current names; only candidate rows are examined.
    if ids:
        projection = audit_projection()
        labels_query = projection.with_only_columns(
            R.id,
            projection.selected_columns.username,
            projection.selected_columns.user_display_name,
            projection.selected_columns.agent_name,
            projection.selected_columns.application_name,
            maintain_column_froms=True,
        )
        for row in db.execute(labels_query.where(R.id.in_(ids))).mappings():
            labels = [
                row.get("user_display_name"),
                row.get("username"),
                row.get("agent_name"),
                row.get("application_name"),
            ]
            if any(
                term.casefold() in str(label).casefold() for label in labels if label
            ):
                matching_ids.add(row["id"])
    conditions.append(
        or_(
            R.id.in_(matching_ids),
            and_(
                R.id.in_(ids),
                or_(
                    R.event_id == term, R.object_id == term, cast(R.id, String) == term
                ),
            ),
        )
    )
    return conditions


def statistics(db: Session, conditions) -> AuditStatistics:
    # Aggregate the full filtered result in SQL; union removes duplicate subject associations.
    count, latest = db.execute(
        select(func.count(), func.max(R.timestamp)).where(*conditions)
    ).one()
    kind, identity = canonical_columns()
    primary = select(kind.label("kind"), identity.label("identity")).where(
        *conditions, kind.is_not(None), identity.is_not(None)
    )
    linked = (
        select(S.subject_type.label("kind"), S.subject_id.label("identity"))
        .join(R, R.id == S.audit_record_id)
        .where(*conditions)
    )
    subjects = (
        db.scalar(select(func.count()).select_from(union(primary, linked).subquery()))
        or 0
    )
    actors = (
        select(R.actor_kind, actor_identity())
        .where(*conditions, R.actor_kind != "anonymous", actor_identity().is_not(None))
        .distinct()
        .subquery()
    )
    return AuditStatistics(
        event_count=count,
        latest_event_at=latest,
        subjects_changed=subjects,
        unique_actors=db.scalar(select(func.count()).select_from(actors)) or 0,
    )


def safe_json(value: object) -> object:
    # Defense in depth also masks nested secret keys in historical metadata.
    if isinstance(value, dict):
        return {
            key: {"value_policy": "redacted"}
            if SENSITIVE_NAME_PATTERN.search(key)
            else safe_json(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [safe_json(item) for item in value]
    return value


def safe_changes(entry: AuditLogEntry) -> dict[str, object] | None:
    # Private or unreviewed fields stay redacted even if an old receipt predates current policy.
    if entry.changes is None:
        return None
    result: dict[str, object] = {}
    for name, value in entry.changes.items():
        try:
            policy = resolve_field_policy(entry.object_type, name)
        except UnregisteredAuditModelError:
            policy = FieldPolicy.REDACT
        if policy == FieldPolicy.REDACT:
            result[name] = {
                "changed": value.get("changed", True)
                if isinstance(value, dict)
                else True,
                "value_policy": "redacted",
            }
        elif policy == FieldPolicy.REFERENCE_ONLY:
            # Revision-backed content may expose only pointers or explicit absence markers.
            change = value if isinstance(value, dict) else {}
            allowed = all(
                isinstance(state, dict)
                and (
                    state.get("present") is False
                    or state.get("type") in ("reference", "revision")
                )
                for state in change.values()
            )
            result[name] = (
                safe_json(value)
                if allowed
                else {"changed": True, "value_policy": "redacted"}
            )
        else:
            result[name] = safe_json(value)
    return result


def enrich(db: Session, rows) -> list[AuditExplorerEntry]:
    # Fetch subject associations in one batch; never issue one query per event.
    entries = [AuditLogEntry.model_validate(row) for row in rows]
    human_labels = {row["id"]: row.get("user_display_name") for row in rows}
    links: dict[int, list[AuditSubjectLink]] = {entry.id: [] for entry in entries}
    if entries:
        for link in db.scalars(
            select(S).where(S.audit_record_id.in_(links)).order_by(S.id)
        ):
            links[link.audit_record_id].append(
                AuditSubjectLink.model_validate(
                    {
                        "subject_type": link.subject_type,
                        "subject_id": link.subject_id,
                        "relationship": link.relationship,
                    }
                )
            )
    # Legacy receipts may have a known root subject but no association row.
    table_types: dict[str, AuditSubjectType] = {
        table: kind for kind, (_, table, _) in SUBJECTS.items()
    }
    for entry in entries:
        kind = entry.subject_type or table_types.get(entry.object_type)
        identity = entry.subject_id or (entry.object_id if kind else None)
        if (
            kind
            and identity
            and not any(link.relationship == "primary" for link in links[entry.id])
        ):
            links[entry.id].insert(
                0,
                AuditSubjectLink(
                    subject_type=kind, subject_id=identity, relationship="primary"
                ),
            )
    names = subject_names(
        db,
        {
            (link.subject_type, link.subject_id)
            for group in links.values()
            for link in group
        },
    )
    result = []
    for entry in entries:
        group = links[entry.id]
        for link in group:
            link.display_name = names.get((link.subject_type, link.subject_id))
        primary = next((link for link in group if link.relationship == "primary"), None)
        identity = (
            entry.actor_id or entry.user_id or entry.agent_id or entry.application_id
        )
        label = (
            human_labels.get(entry.id)
            or entry.username
            or entry.agent_name
            or entry.application_name
        )
        actor_label = label or (
            f"{entry.actor_kind.title()} #{identity}"
            if identity is not None
            else f"{entry.actor_kind.title()} (identity not recorded)"
        )
        data = entry.model_dump()
        # Never expose values under secret keys, including legacy receipts.
        data["changes"] = safe_changes(entry)
        data["event_metadata"] = safe_json(entry.event_metadata)
        if primary:
            data.update(
                subject_type=primary.subject_type, subject_id=primary.subject_id
            )
        result.append(
            AuditExplorerEntry.model_validate(
                {
                    **data,
                    "subject_label": primary.display_name if primary else None,
                    "actor_label": actor_label,
                    "subjects": group,
                }
            )
        )
    return result


def search_records(
    db: Session,
    actor: User,
    filters: AuditSearch,
    cursor: str | None = None,
    limit: int = 25,
) -> AuditExplorerPage:
    # A page and its KPIs share one snapshot and transaction; new inserts cannot shift later pages.
    if not 1 <= limit <= 100:
        raise HTTPException(422, "Choose a page size between 1 and 100")
    snapshot = read_snapshot(db, actor, filters, cursor)
    conditions = filtered_conditions(db, filters, snapshot)
    summary = statistics(db, conditions)
    paged = list(conditions)
    if snapshot.before_time is not None and snapshot.before_id is not None:
        stamp = snapshot.before_time.replace(tzinfo=None)
        paged.append(
            or_(
                R.timestamp < stamp,
                and_(R.timestamp == stamp, R.id < snapshot.before_id),
            )
        )
    rows = (
        db.execute(
            audit_projection()
            .where(*paged)
            .order_by(R.timestamp.desc(), R.id.desc())
            .limit(limit + 1)
        )
        .mappings()
        .all()
    )
    items = enrich(db, rows[:limit])
    next_cursor = None
    if len(rows) > limit:
        last = items[-1]
        next_cursor = sign_snapshot(
            snapshot.model_copy(
                update={"before_time": last.timestamp, "before_id": last.id}
            )
        )
    root = snapshot.model_copy(update={"before_time": None, "before_id": None})
    return AuditExplorerPage(
        filters=filters,
        items=items,
        statistics=summary,
        next_cursor=next_cursor,
        snapshot=sign_snapshot(root),
        date_from=snapshot.start,
        date_to=snapshot.end,
    )


def event_detail(db: Session, actor: User, identifier: str) -> AuditExplorerEntry:
    # Stable UUIDs and numeric legacy receipt IDs use one administrator-only detail contract.
    require_admin(actor)
    condition = R.event_id == identifier
    if identifier.isascii() and identifier.isdecimal() and len(identifier) <= 10:
        condition = R.id == int(identifier)
    rows = db.execute(audit_projection().where(condition).limit(1)).mappings().all()
    if not rows:
        raise HTTPException(404, "Audit event not found")
    return enrich(db, rows)[0]


def export_records(
    db: Session, actor: User, filters: AuditSearch, token: str | None, format: str
) -> str:
    # A bounded export uses exactly the same filters and authorization as browsing.
    snapshot = read_snapshot(db, actor, filters, token)
    conditions = filtered_conditions(db, filters, snapshot)
    if (db.scalar(select(func.count()).where(*conditions)) or 0) > MAX_EXPORT:
        raise HTTPException(
            422, "Export is limited to 5,000 events. Narrow your filters."
        )
    rows = (
        db.execute(
            audit_projection()
            .where(*conditions)
            .order_by(R.timestamp.desc(), R.id.desc())
            .limit(MAX_EXPORT + 1)
        )
        .mappings()
        .all()
    )
    if len(rows) > MAX_EXPORT:
        raise HTTPException(
            422, "Export is limited to 5,000 events. Narrow your filters."
        )
    items = [entry.model_dump(mode="json") for entry in enrich(db, rows)]
    if format == "json":
        return json.dumps(items, ensure_ascii=False)
    output = io.StringIO(newline="")
    columns = list(AuditExplorerEntry.model_fields)
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow(columns)
    for item in items:
        values = []
        for column in columns:
            value = item[column]
            text = (
                json.dumps(value, ensure_ascii=False)
                if isinstance(value, dict | list)
                else ""
                if value is None
                else str(value)
            )
            # Leading whitespace must not hide a spreadsheet formula from neutralization.
            values.append(
                "'" + text
                if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r"))
                or text.startswith(("\t", "\r", "\n"))
                else text
            )
        writer.writerow(values)
    return "\ufeff" + output.getvalue()
