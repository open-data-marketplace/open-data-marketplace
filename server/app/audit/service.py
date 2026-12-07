"""Audit ORM and bulk mutations atomically without copying application content."""

import re
from dataclasses import dataclass
from typing import NoReturn

from sqlalchemy import Delete, Insert, Table, Update, event, inspect, select
from sqlalchemy.engine import Result
from sqlalchemy.orm import ORMExecuteState, Session
from sqlalchemy.sql.elements import BindParameter, TextClause

from app.assets.history_model import AssetHistory
from app.audit.capture import (
    UNSUPPORTED,
    AuditCaptureError,
    UnsupportedMutationError,
    build_event,
    changed_columns,
    column_values,
    load_preimages,
    normalize,
    resolve_subjects,
)
from app.audit.context import (
    AuditContext,
    MissingAuditContextError,
    bind_audit_context,
    clear_audit_context,
    current_audit_context,
    has_deferred_actor,
)
from app.audit.coverage import (
    COVERAGE,
    COVERED,
    MAINTENANCE_IDENTITIES,
    AuditModelPolicy,
    Coverage,
    covered_tables,
)
from app.audit.events import AuditSubject
from app.audit.metrics import record_metric
from app.audit.model import AuditRecord, AuditRecordSubject
from app.audit.scan_activity import is_scan_activity
from app.audit.security import record_security_event
from app.audit.vocabulary import AuditOperation
from app.audit.writer import insert_prepared, prepare_events
from app.authorization.principal import (
    AgentPrincipal,
    ApplicationPrincipal,
    PublicationPrincipal,
)
from app.core.database.base import Base
from app.data_issues.model import DataIssueEvent

# Derived state and read receipts are not human changes to Marketplace records.
EXCLUDED_TABLES = frozenset(
    {
        "asset_history",
        "audit_record",
        "audit_record_subject",
        "data_issue_event",
        "agent_generation_capacity",
        "agent_generation_lease",
        "mcp_invocation",
        "mcp_use_case_request",
        "oidc_flow",
        "semantic_index_job",
        "semantic_index_record",
        "semantic_worker_heartbeat",
    }
)
IGNORED_FIELDS = frozenset({"created_at", "updated_at", "last_login_at"})
# Only controlled authority labels and numeric references may retain changed values.
GOVERNANCE_FIELDS = frozenset(
    {
        "role",
        "domain_role",
        "user_id",
        "agent_id",
        "permissions",
        "domain_id",
        # Domain associations explain source custody, hierarchy and responsibility changes.
        "application_domain_id",
        "parent_application_domain_id",
        "data_domain_id",
        "source_system_id",
        "owner_id",
        "functional_owner_id",
        "glossary_owner_id",
        "business_term_owner_id",
        "data_product_owner_id",
        "use_case_owner_id",
        # Strategy receipts identify the classification and controlled links without copying justification text.
        "strategic_importance",
        "strategic_assessed_by_user_id",
        "strategic_driver_id",
        "use_case_id",
        "application_owner_id",
        "application_domain_owner_id",
        "data_owner_id",
        "enabled",
        "is_disabled",
        "is_enabled",
        "is_active",
        # Tag receipts retain the target identity and label reference, never private entity content.
        "tag_id",
        # Confidentiality receipts explain decisions without retaining catalogue content.
        "classification_id",
        "target_type",
        "target_id",
        "entity_type",
        "entity_id",
        "assigned_by",
        # Discussion receipts retain references, never comment bodies or moderation reasons.
        "comment_id",
        "parent_id",
        "author_id",
        "author_agent_id",
        "edited_by",
        "deleted_by",
        # CDE governance receipts retain accountable people and the stable term, never justification content.
        "business_term_id",
        "approved_by",
        "retired_by",
        "steward_id",
        "created_by",
    }
)


def set_audit_actor(db: Session, actor: PublicationPrincipal) -> None:
    # Capture identity before writes, including service calls outside HTTP routing.
    if (
        not isinstance(actor, AgentPrincipal | ApplicationPrincipal)
        and actor.id is None
    ):
        # Self-registration: the person's identifier exists only after the first flush.
        clear_audit_context(db)
        db.info["audit_actor"] = actor
        return
    bind_audit_context(db, AuditContext.for_principal(actor))


def set_audit_context(db: Session, context: AuditContext) -> None:
    # Assistant, system and delegated callers bind their own verified context.
    bind_audit_context(db, context)


_PENDING = "audit_pending"
_MAX_BULK_ROWS = 10_000
_VIEW_ONLY_ACTIVITY = frozenset({"view", "open", "search_click"})
_RAW_MUTATION = re.compile(
    r"^\s*(insert|replace|update|delete|truncate|alter|drop|rename)\b", re.IGNORECASE
)


@dataclass
class _Pending:
    row: Base
    policy: AuditModelPolicy
    operation: AuditOperation
    fields: list[str]
    before: dict[str, object] | None
    # Update and delete subjects are resolved before the rows can disappear.
    subjects: tuple[AuditSubject, ...] | None = None


def _require_context(
    db: Session, policy: AuditModelPolicy, operation: str
) -> AuditContext | None:
    """Return the trusted actor (None while a registrant's id is pending), or refuse the write and roll the transaction back."""
    context = current_audit_context(db)
    if context is None and has_deferred_actor(db):
        return None
    if context is None:
        # Fail closed: a covered change without a verified actor must never commit.
        db.rollback()
        raise MissingAuditContextError(
            f"Trusted audit context required to {operation} '{policy.table}'"
        )
    if policy.coverage is Coverage.MAINTENANCE and not (
        context.actor_kind == "system" and context.actor_id in MAINTENANCE_IDENTITIES
    ):
        db.rollback()
        raise MissingAuditContextError(
            f"'{policy.table}' may only be changed by trusted maintenance"
        )
    return context


def _policy_for(table: str) -> AuditModelPolicy:
    policy = COVERAGE.get(table)
    if policy is None:
        # A new model must be classified before it can be written.
        raise AuditCaptureError(f"Table '{table}' has no audit coverage declaration")
    return policy


def _differing(
    before: dict[str, object], after: dict[str, object], fields: list[str]
) -> list[str]:
    # An assignment that leaves the stored value unchanged is not a change.
    differing = []
    for name in fields:
        old, new = normalize(before.get(name)), normalize(after.get(name))
        if (
            old is UNSUPPORTED
            or new is UNSUPPORTED
            or old != new
            or type(old) is not type(new)
        ):
            differing.append(name)
    return differing


def _update_subjects(
    policy: AuditModelPolicy,
    table: Table,
    before: dict[str, object],
    after: dict[str, object],
    db: Session,
) -> tuple[AuditSubject, ...]:
    connection = db.connection()
    subjects = list(resolve_subjects(policy, table, after, connection))
    previous = resolve_subjects(policy, table, before, connection)[0]
    # A child moved between parents stays discoverable from its former parent.
    if all((s.type, s.id) != (previous.type, previous.id) for s in subjects):
        subjects.append(AuditSubject(previous.type, previous.id, "affected"))
    return tuple(subjects)


@event.listens_for(Session, "before_flush")
def collect_changes(db: Session, _context: object, _instances: object) -> None:
    # Audit records are append-only through application sessions, regardless of caller.
    if any(
        isinstance(
            row, AuditRecord | AuditRecordSubject | DataIssueEvent | AssetHistory
        )
        for row in db.dirty | db.deleted
    ):
        _refuse_tampering(db)
    # Scan observations, including changed Assets, live in durable run history without audit receipts.
    if is_scan_activity(db):
        return
    pending: list[_Pending] = []
    for group, operation in (
        (db.new, "create"),
        (db.dirty, "update"),
        (db.deleted, "delete"),
    ):
        for row in group:
            if not isinstance(row, Base):
                continue
            policy = _policy_for(row.__tablename__)
            if policy.coverage is Coverage.EXCLUDED:
                continue
            # Browsing may create activity receipts, but reads never create audit history.
            if (
                policy.table == "marketplace_activity"
                and operation == "create"
                and getattr(row, "event_type", None) in _VIEW_ONLY_ACTIVITY
            ):
                continue
            state = inspect(row)
            if operation == "create":
                fields = [
                    name for name in column_values(state) if name not in _ignored(state)
                ]
            elif operation == "update":
                fields = [
                    name
                    for name in changed_columns(state)
                    if name not in _ignored(state)
                ]
                if not fields:
                    continue
            else:
                fields = []
            _require_context(db, policy, operation)
            if operation not in policy.operations:
                db.rollback()
                raise UnsupportedMutationError(
                    f"'{policy.table}' does not support {operation} mutations"
                )
            pending.append(
                _Pending(row, policy, operation, fields, None)  # type: ignore[arg-type]
            )
    _attach_preimages(db, pending)
    db.info[_PENDING] = [
        item for item in pending if item.fields or item.operation != "update"
    ]


def _ignored(state: object) -> frozenset[str]:
    # Source observations are run progress, not repeated edits to the Asset's semantic metadata.
    table = getattr(getattr(state, "mapper", None), "local_table", None)
    if getattr(table, "name", None) == "asset":
        return IGNORED_FIELDS | {"last_seen_at", "assignment_resolved_at"}
    return IGNORED_FIELDS


def _attach_preimages(db: Session, pending: list[_Pending]) -> None:
    """Read stored rows for updates and deletes so old values are never inferred."""
    by_table: dict[str, list[_Pending]] = {}
    for item in pending:
        if item.operation != "create":
            by_table.setdefault(item.policy.table, []).append(item)
    connection = db.connection()
    for name, items in by_table.items():
        table = Base.metadata.tables[name]
        identities = [tuple(inspect(i.row).identity or ()) for i in items]
        stored = load_preimages(connection, table, identities)
        for item, identity in zip(items, identities, strict=True):
            found = stored.get(identity)
            item.before = None if found is None else dict(found)
            state = inspect(item.row)
            if item.before is None:
                # The row vanished concurrently; describe it from loaded state only.
                item.before = column_values(state)
            if item.operation == "update":
                after = {
                    **item.before,
                    **{f: column_values(state)[f] for f in item.fields},
                }
                item.fields = _differing(item.before, after, item.fields)
                if not item.fields:
                    continue
                item.subjects = _update_subjects(
                    item.policy, table, item.before, after, db
                )
            else:
                # A deletion records every approved pre-delete field.
                item.fields = [n for n in item.before if n not in IGNORED_FIELDS]
                item.subjects = resolve_subjects(
                    item.policy, table, item.before, connection
                )


@event.listens_for(Session, "after_flush_postexec")
def persist_changes(db: Session, _context: object) -> None:
    # Generated object and self-registration IDs now exist; events share this transaction.
    pending: list[_Pending] = db.info.pop(_PENDING, [])
    if not pending:
        return
    context = current_audit_context(db)
    if context is None:
        raise MissingAuditContextError("Trusted audit context was lost during flush")
    connection = db.connection()
    events = []
    for item in pending:
        state = inspect(item.row)
        table = Base.metadata.tables[item.policy.table]
        identity = ",".join(str(value) for value in state.identity or ())
        if item.operation == "create":
            after: dict[str, object] | None = column_values(state)
            subjects = resolve_subjects(item.policy, table, after, connection)
            before = None
            attribution_row = after
        elif item.operation == "update":
            before = item.before
            current = column_values(state)
            after = {**(before or {}), **{f: current[f] for f in item.fields}}
            subjects = item.subjects or resolve_subjects(
                item.policy, table, after, connection
            )
            attribution_row = after
        else:
            before, after = item.before, None
            subjects = item.subjects or ()
            attribution_row = before or {}
        governance = _governance(item.fields, before, after)
        events.append(
            build_event(
                item.policy,
                context,
                item.operation,
                identity,
                subjects,
                item.fields,
                before,
                after,
                governance,
                attribution_row,
            )
        )
    prepared = prepare_events(db, [(e, context) for e in events])
    try:
        insert_prepared(db, prepared)
    except Exception as error:
        # The flush fails, so the business change cannot commit without its audit record.
        record_metric("writer_failures", reason=type(error).__name__)
        raise


def _refuse_tampering(db: Session | None) -> NoReturn:
    """Reject an attempt to rewrite audit history and keep independent evidence of it."""
    context = current_audit_context(db) if db is not None else None
    record_security_event(
        "authorize",
        "audit_record_protected",
        actor=context,
        source=context.source if context else "api",
    )
    raise ValueError(
        "Audit, Asset history and Data Issue event records cannot be updated or deleted"
    )


def _governance(
    fields: list[str], before: dict[str, object] | None, after: dict[str, object] | None
) -> dict[str, object]:
    # Only controlled authority labels and numeric references keep changed values.
    safe_before = (
        {f: before[f] for f in fields if f in GOVERNANCE_FIELDS and f in before}
        if before is not None
        else {}
    )
    safe_after = (
        {f: after[f] for f in fields if f in GOVERNANCE_FIELDS and f in after}
        if after is not None
        else {}
    )
    return (
        {"before": safe_before, "after": safe_after}
        if safe_before or safe_after
        else {}
    )


def _mutated_table(statement: object) -> Table:
    table = getattr(statement, "table", None)
    if not isinstance(table, Table):
        raise UnsupportedMutationError("Audited mutations require a mapped table")
    return table


def _reject_raw_sql(statement: TextClause, db: Session) -> None:
    # Not a SQL parser: textual DML that names a covered table is refused outright.
    text_sql = str(statement)
    if not _RAW_MUTATION.match(text_sql):
        return
    for name in covered_tables():
        if re.search(rf"\b{re.escape(name)}\b", text_sql, re.IGNORECASE):
            db.rollback()
            raise UnsupportedMutationError(
                f"Raw SQL cannot change audited table '{name}'; use the audited services"
            )


def _audit_single_insert(
    state: ORMExecuteState, statement: Insert, table: Table
) -> Result | None:
    """Audit a one-row INSERT with literal values; every other INSERT shape is refused."""
    db = state.session
    policy = _policy_for(table.name)
    context = _require_context(db, policy, "create")
    if context is None:
        db.rollback()
        raise MissingAuditContextError("Bulk changes need a resolved audit actor")
    values = statement._values or {}
    multi = getattr(statement, "_multi_values", None)
    if (
        "create" not in policy.operations
        or multi
        or getattr(statement, "_post_values_clause", None) is not None
        or getattr(statement, "select", None) is not None
        or state.parameters is not None
        or not values
        or not all(
            isinstance(v, BindParameter) and v.callable is None for v in values.values()
        )
    ):
        raise UnsupportedMutationError(
            f"Direct INSERT into audited table '{table.name}' must be a single literal row"
        )
    db.flush()
    result = state.invoke_statement()
    key_names = [column.name for column in table.primary_key.columns]
    after: dict[str, object] = {
        getattr(key, "name", str(key)): value.value for key, value in values.items()
    }
    after.update(
        zip(
            key_names, getattr(result, "inserted_primary_key", None) or (), strict=False
        )
    )
    identity = ",".join(str(after.get(name)) for name in key_names)
    fields = [name for name in after if name not in IGNORED_FIELDS]
    try:
        subjects = resolve_subjects(policy, table, after, db.connection())
        event_ = build_event(
            policy,
            context,
            "create",
            identity,
            subjects,
            fields,
            None,
            after,
            _governance(fields, None, after),
            after,
        )
        insert_prepared(db, prepare_events(db, [(event_, context)]))
    except Exception:
        # The row is already inserted; refuse to leave it without its audit event.
        db.rollback()
        raise
    return result


@event.listens_for(Session, "do_orm_execute", retval=True)
def audit_bulk_changes(state: ORMExecuteState) -> Result | None:
    # Domain cascades and credential cleanup use bulk SQL instead of ORM deletion.
    statement = state.statement
    db = state.session
    # Only the explicit Source purge may request a history DELETE; PostgreSQL checks ownership.
    if (
        isinstance(statement, (Update, Delete))
        and _mutated_table(statement).name == "asset_history"
        and not (
            isinstance(statement, Delete)
            and state.execution_options.get("asset_history_source_purge") is True
        )
    ):
        _refuse_tampering(db)
    # Protected history remains append-only even during trusted scan execution.
    if isinstance(statement, (Update, Delete)) and _mutated_table(statement).name in {
        "audit_record",
        "audit_record_subject",
        "data_issue_event",
    }:
        _refuse_tampering(db)
    if isinstance(statement, TextClause):
        _reject_raw_sql(statement, db)
        return None
    if is_scan_activity(db):
        return None
    if isinstance(statement, Insert):
        table = _mutated_table(statement)
        if table.name not in covered_tables():
            return None
        return _audit_single_insert(state, statement, table)
    if not isinstance(statement, (Update, Delete)):
        return None
    table = _mutated_table(statement)
    if table.name in {"audit_record", "audit_record_subject", "data_issue_event"}:
        _refuse_tampering(state.session)
    policy = _policy_for(table.name)
    if policy.coverage is Coverage.EXCLUDED:
        return None
    operation: AuditOperation = "update" if isinstance(statement, Update) else "delete"
    context = _require_context(db, policy, operation)
    if context is None:
        db.rollback()
        raise MissingAuditContextError("Bulk changes need a resolved audit actor")
    if operation not in policy.operations:
        db.rollback()
        raise UnsupportedMutationError(
            f"'{policy.table}' does not support {operation} mutations"
        )
    if state.parameters is not None and not isinstance(state.parameters, dict):
        raise UnsupportedMutationError(
            "Bulk parameter sets on audited tables are not supported; use the ORM"
        )
    where = statement.whereclause
    if where is not None and set(where._from_objects) - {table}:
        raise UnsupportedMutationError(
            "Multi-table UPDATE/DELETE on audited tables is not supported"
        )
    literal: dict[str, object] = {}
    expressions: list[str] = []
    if isinstance(statement, Update):
        if getattr(statement, "_ordered_values", None) or getattr(
            statement, "_multi_values", None
        ):
            raise UnsupportedMutationError("Unsupported UPDATE shape on audited table")
        for key, value in (statement._values or {}).items():
            name = getattr(key, "name", str(key))
            if isinstance(value, BindParameter) and value.callable is None:
                literal[name] = value.value
            else:
                expressions.append(name)
    # Flush first and lock matching rows so the receipt describes exactly this mutation.
    db.flush()
    query = select(*table.c)
    if where is not None:
        query = query.where(where)
    stored = [dict(row) for row in db.execute(query.with_for_update()).mappings()]
    if len(stored) > _MAX_BULK_ROWS:
        raise UnsupportedMutationError(
            "Bulk mutation touches too many audited rows; split the operation"
        )
    connection = db.connection()
    key_names = [column.name for column in table.primary_key.columns]
    events = []
    for before in stored:
        identity = ",".join(str(before[name]) for name in key_names)
        if operation == "update":
            after = {**before, **literal}
            fields = _differing(before, after, list(literal)) + expressions
            if not fields:
                continue
            subjects = _update_subjects(policy, table, before, after, db)
            row_after: dict[str, object] | None = after
        else:
            # Bulk cleanup preserves the same policy-filtered pre-delete evidence as ORM deletion.
            fields = [name for name in before if name not in IGNORED_FIELDS]
            row_after = None
            subjects = resolve_subjects(policy, table, before, connection)
        events.append(
            build_event(
                policy,
                context,
                operation,
                identity,
                subjects,
                fields,
                before,
                row_after,
                _governance(fields, before, row_after),
                before,
                expression_fields=expressions,
            )
        )
    prepared = prepare_events(db, [(e, context) for e in events])
    # Write receipts only after the mutation succeeds, even if a caller catches its error.
    result = state.invoke_statement()
    if prepared:
        try:
            insert_prepared(db, prepared)
        except Exception:
            # Bulk SQL does not invalidate the Session itself; fail closed explicitly.
            db.rollback()
            raise
    return result


@event.listens_for(Session, "after_soft_rollback")
def discard_pending_changes(db: Session, _previous: object) -> None:
    # A failed flush or savepoint must not leak pending receipts into a later transaction.
    db.info.pop(_PENDING, None)


__all__ = [
    "COVERED",
    "EXCLUDED_TABLES",
    "set_audit_actor",
    "set_audit_context",
]
