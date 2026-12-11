"""Stage and remediate complete workbooks, then atomically apply existing term lifecycle services."""

import hashlib
import json
import unicodedata
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import HTTPException
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.audit.events import AuditEvent, AuditSubject
from app.audit.service import set_audit_actor
from app.audit.writer import write_audit_event
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contributions import require_resource_contribution
from app.business_terms import service as terms
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermCreate, WorkingRevisionWrite
from app.core.database.locks import lock_transaction
from app.data_products.model import DataProductBusinessTerm
from app.glossaries import service as glossary_service
from app.glossaries.excel import repository
from app.glossaries.excel.model import ExcelImport, ExcelImportRow
from app.glossaries.excel.schemas import (
    CommitResult,
    FieldChange,
    ImportIssue,
    ImportSummary,
    ImportView,
    RowPatch,
    RowResult,
    StagedValidation,
)
from app.glossaries.excel.settings import excel_settings
from app.glossaries.excel.workbook import (
    CellValues,
    build_workbook,
    identity_payload,
    identity_valid,
    parse_workbook,
    signed,
)
from app.glossaries.model import Glossary
from app.relationships.models.relationship import BusinessTermRelationship
from app.tags.authorization import require_enabled_user
from app.taxonomy.service import sanitize_filename
from app.users.model import User


def now() -> datetime:
    # MySQL stores UTC-naive timestamps consistently with term revisions and existing import workflows.
    return datetime.now(UTC).replace(tzinfo=None)


def normalized_name(value: str) -> str:
    # Conservative workbook duplicate checks prevent case/accent variants from introducing conflicting glossary concepts.
    return "".join(
        character
        for character in unicodedata.normalize("NFKD", value.strip().casefold())
        if not unicodedata.combining(character)
    )


def editing_values(
    content: repository.ContentSnapshot, term: BusinessTerm, *, manager: bool
) -> CellValues:
    # Readers never receive unpublished working content; editors round-trip the actual editable revision.
    revision_id = (
        (term.working_revision_id if manager else None)
        or term.published_revision_id
        or term.working_revision_id
    )
    revision = content.revisions.get(revision_id) if revision_id else None
    owner = content.owners.get(term.business_term_owner_id)
    return {
        "term_id": str(term.id),
        "name": revision.name if revision else term.name,
        "definition": revision.definition if revision else term.definition,
        "status": revision.state if revision else term.status,
        "owner_email": owner.email if owner else "",
        "owner_name": " ".join(filter(None, (owner.firstname, owner.lastname))).strip()
        or owner.display_name
        or owner.username
        if owner
        else "",
        "properties": json.dumps(
            content.properties.get(revision_id, []) if revision_id else [],
            ensure_ascii=False,
        ),
        "row_version": str(term.row_version),
        "revision_id": str(revision_id or ""),
        "archived": str(term.archived).lower(),
    }


def export(
    db: Session, glossary_id: int, actor: User, *, template: bool = False
) -> tuple[Glossary, bytes]:
    # Export is an authenticated read; the template also works for authors before any terms exist.
    require_enabled_user(actor)
    glossary = glossary_service.get_readable_glossary(db, glossary_id, actor)
    output = []
    if not template:
        manager = glossary_service.can_manage(db, glossary, actor)
        content = repository.snapshot(db, glossary.id, excel_settings())
        for term in content.terms.values():
            values = editing_values(content, term, manager=manager)
            values["identity_token"] = signed(identity_payload(glossary.id, values))
            output.append(values)
    return glossary, build_workbook(glossary.id, output)


def access(
    db: Session,
    glossary_id: int,
    actor: User,
    import_id: str | None = None,
    *,
    lock: bool = False,
) -> tuple[Glossary, ExcelImport | None]:
    # Scope and uploader identity are checked on every endpoint, even for administrator retry requests.
    require_enabled_user(actor)
    glossary = glossary_service.get_readable_glossary(db, glossary_id, actor)
    glossary_service.require_manage(db, glossary, actor)
    if import_id is None:
        return glossary, None
    statement = select(ExcelImport).where(
        ExcelImport.id == import_id,
        ExcelImport.glossary_id == glossary_id,
        ExcelImport.uploaded_by == actor.id,
    )
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    row = db.scalar(statement)
    if row is None:
        raise HTTPException(404, "Excel import not found")
    if row.expires_at <= now():
        raise HTTPException(
            410,
            {
                "code": "import_expired",
                "message": "This temporary import has expired; upload a new workbook.",
            },
        )
    return glossary, row


def issue(
    code: str, field: str | None, message: str, *, warning: bool = False
) -> ImportIssue:
    # Stable codes let clients group errors without parsing English exception strings.
    return ImportIssue(
        code=code,
        field=field,
        message=message,
        severity="warning" if warning else "error",
    )


def validate(
    db: Session,
    glossary: Glossary,
    actor: User,
    staged: list[ExcelImportRow],
    *,
    lock: bool = False,
    committing: bool = False,
) -> ImportSummary:
    # One bulk snapshot supplies identities, both revisions, repeatable properties and owners for the entire proposal.
    content = repository.snapshot(db, glossary.id, excel_settings(), lock=lock)
    users = repository.email_users(
        db,
        {
            (row.values.get("owner_email") or "").strip().lower()
            for row in staged
            if (row.values.get("owner_email") or "").strip()
        },
        lock=lock,
    )
    names: dict[str, set[int]] = defaultdict(set)
    for term in content.terms.values():
        names[normalized_name(term.name)].add(term.id)
        if term.working_revision_id in content.revisions:
            names[
                normalized_name(content.revisions[term.working_revision_id].name)
            ].add(term.id)
    ids = Counter(
        row.values.get("term_id") for row in staged if row.values.get("term_id")
    )
    proposed_names = Counter(
        normalized_name(row.values.get("name") or "") for row in staged
    )
    # A workbook cannot silently publish pending relationship additions/removals that it never represented for review.
    relationship_proposals = select(BusinessTermRelationship.subject_term_id).where(
        BusinessTermRelationship.owning_glossary_id == glossary.id,
        or_(
            BusinessTermRelationship.state == "draft",
            BusinessTermRelationship.pending_retirement.is_(True),
        ),
    )
    product_proposals = (
        select(DataProductBusinessTerm.business_term_id)
        .join(BusinessTerm)
        .where(
            BusinessTerm.glossary_id == glossary.id,
            or_(
                DataProductBusinessTerm.state == "draft",
                DataProductBusinessTerm.pending_retirement.is_(True),
            ),
        )
    )
    if lock:
        # Current locking reads include proposals committed after MySQL's first consistent request snapshot.
        relationship_proposals = relationship_proposals.with_for_update()
        product_proposals = product_proposals.with_for_update()
    pending_terms = set(db.scalars(relationship_proposals))
    pending_terms.update(db.scalars(product_proposals))
    # Checked outcomes are reusable only inside this one glossary/request; authority is refreshed for every commit.
    creation_checks: dict[tuple[int, str], HTTPException | None] = {}
    publication_error: HTTPException | None = None
    publication_checked = False
    summary = ImportSummary(total=len(staged))
    for row in staged:
        values = row.values
        problems: list[ImportIssue] = []
        changes: list[FieldChange] = []
        term = None
        term_id = None
        raw_id = (values.get("term_id") or "").strip()
        if raw_id:
            if (
                len(raw_id) > 10
                or not raw_id.isascii()
                or not raw_id.isdecimal()
                or not 0 < int(raw_id) <= 2**31 - 1
            ):
                problems.append(
                    issue(
                        "invalid_id",
                        "term_id",
                        "Business Term ID must be a positive internal integer ID.",
                    )
                )
            else:
                term_id = int(raw_id)
                term = content.terms.get(term_id)
                if term is None:
                    problems.append(
                        issue(
                            "term_scope",
                            "term_id",
                            "This ID does not identify a term in the target glossary.",
                        )
                    )
            if not identity_valid(glossary.id, values):
                problems.append(
                    issue(
                        "protected_metadata",
                        "row_version",
                        "Protected identity/version cells changed; use a fresh export.",
                    )
                )
            if ids[values.get("term_id")] > 1:
                problems.append(
                    issue(
                        "duplicate_id",
                        "term_id",
                        "Each Business Term ID may occur only once in a workbook.",
                    )
                )
        elif any(
            values.get(key) for key in ("row_version", "revision_id", "identity_token")
        ) or values.get("archived") not in (None, "", "false"):
            problems.append(
                issue(
                    "protected_metadata",
                    "term_id",
                    "New rows require blank IDs, versions and identity tokens, and must not be archived.",
                )
            )
        baseline = editing_values(content, term, manager=True) if term else {}
        conflict = False
        if term and identity_valid(glossary.id, values):
            if (
                values.get("row_version") != str(term.row_version)
                or values.get("revision_id") != baseline.get("revision_id")
                or values.get("archived") != baseline.get("archived")
            ):
                problems.append(
                    issue(
                        "concurrent_change",
                        "row_version",
                        "The term or its working revision changed after export. Download and review a fresh workbook.",
                    )
                )
                conflict = True
        for field in ("name", "definition"):
            if ILLEGAL_CHARACTERS_RE.search(values.get(field) or ""):
                problems.append(
                    issue(
                        "unsupported_text",
                        field,
                        "This value contains characters Excel cannot represent safely.",
                    )
                )
        name = values.get("name") or ""
        key = normalized_name(name)
        if proposed_names[key] > 1 or (
            names.get(key, set()) - ({term_id} if term_id else set())
        ):
            problems.append(
                issue(
                    "duplicate_name",
                    "name",
                    "The name conflicts with another staged or existing glossary term.",
                )
            )
        owner = None
        email = (values.get("owner_email") or "").strip().lower()
        if not email and term:
            owner = content.owners.get(term.business_term_owner_id)
        elif email:
            matches = users.get(email, [])
            if len(matches) == 1:
                owner = matches[0]
            else:
                problems.append(
                    issue(
                        "ambiguous_owner" if matches else "unknown_owner",
                        "owner_email",
                        "Owner Email must resolve to exactly one existing Marketplace user.",
                    )
                )
        else:
            problems.append(
                issue(
                    "owner_required",
                    "owner_email",
                    "New terms require Owner Email; users are never created by import.",
                )
            )
        status = (
            (values.get("status") or "").strip().lower()
            or baseline.get("status")
            or "draft"
        )
        properties_text = values.get("properties")
        properties = json.loads(baseline.get("properties") or "[]")
        if properties_text:
            try:
                properties = json.loads(properties_text)
            except (ValueError, TypeError, RecursionError):
                problems.append(
                    issue(
                        "invalid_properties",
                        "properties",
                        "Properties JSON must be an ordered list of name/value objects.",
                    )
                )
        command = None
        try:
            data = BusinessTermCreate.model_validate(
                {
                    "glossary_id": glossary.id,
                    "name": name,
                    "definition": values.get("definition") or "",
                    "status": status,
                    "business_term_owner_id": owner.id if owner else actor.id,
                    "properties": properties,
                }
            )
            command = data.model_dump(mode="json")
            if owner:
                if term:
                    for field, value in (
                        ("name", data.name),
                        ("definition", data.definition),
                        ("status", data.status),
                        ("properties", [p.model_dump() for p in data.properties]),
                    ):
                        before = (
                            json.loads(baseline["properties"] or "[]")
                            if field == "properties"
                            else baseline.get(field)
                        )
                        if before != value:
                            changes.append(
                                FieldChange(field=field, before=before, after=value)
                            )
                    if owner.id != term.business_term_owner_id:
                        changes.append(
                            FieldChange(
                                field="owner_email",
                                before=baseline.get("owner_email"),
                                after=owner.email,
                            )
                        )
                        terms.validate_owner_change(db, owner.id, actor)
                    if changes:
                        terms.require_active(term)
                else:
                    check_key = (owner.id, data.status)
                    if check_key not in creation_checks:
                        try:
                            terms.validate_creation(db, data, actor)
                            creation_checks[check_key] = None
                        except HTTPException as error:
                            creation_checks[check_key] = error
                    creation_error = creation_checks[check_key]
                    if creation_error:
                        raise creation_error
                needs_publication = status == "published" and (
                    not term or any(c.field != "owner_email" for c in changes)
                )
                if needs_publication:
                    if not publication_checked:
                        try:
                            terms.require_publication_authority(
                                db, term or BusinessTerm(glossary_id=glossary.id), actor
                            )
                        except HTTPException as error:
                            publication_error = error
                        publication_checked = True
                    if publication_error:
                        raise publication_error
                    if term and term.id in pending_terms:
                        problems.append(
                            issue(
                                "pending_relationships",
                                "status",
                                "Review and publish pending relationship changes through the normal term workflow before publishing with Excel.",
                            )
                        )
                if (
                    status == "draft"
                    and term
                    and term.published_revision_id
                    and changes
                ):
                    problems.append(
                        issue(
                            "published_revision_preserved",
                            "status",
                            "A separate working draft will be saved; the published revision stays visible.",
                            warning=True,
                        )
                    )
                if values.get("owner_name") and values.get("owner_name") != (
                    baseline.get("owner_name") or ""
                ):
                    problems.append(
                        issue(
                            "informational_owner_name",
                            "owner_name",
                            "Owner Name is informational; only Owner Email identifies the owner.",
                            warning=True,
                        )
                    )
                previous_owner = (
                    StagedValidation.model_validate(row.validation).owner_id
                    if row.validation
                    else None
                )
                if (
                    committing
                    and previous_owner is not None
                    and previous_owner != owner.id
                ):
                    problems.append(
                        issue(
                            "owner_identity_changed",
                            "owner_email",
                            "This email now resolves to a different user; review a new import.",
                        )
                    )
                    conflict = True
        except ValidationError as error:
            for detail in error.errors(include_input=False, include_url=False):
                field = str(detail["loc"][0]) if detail["loc"] else None
                if field == "business_term_owner_id":
                    field = "owner_email"
                problems.append(issue("field_validation", field, detail["msg"]))
        except HTTPException as error:
            problems.append(
                issue(
                    "permission_denied"
                    if error.status_code == 403
                    else "lifecycle_validation",
                    "status"
                    if error.status_code == 403 and status == "published"
                    else None,
                    str(error.detail),
                )
            )
        blocking = any(p.severity == "error" for p in problems)
        outcome = (
            "conflict"
            if conflict
            else "invalid"
            if blocking
            else "new"
            if not term
            else "updated"
            if changes
            else "unchanged"
        )
        setattr(summary, outcome, getattr(summary, outcome) + 1)
        row.validation = StagedValidation.model_validate(
            {
                "outcome": outcome,
                "term_id": term_id,
                "owner_id": owner.id if owner else None,
                "changes": changes,
                "issues": problems,
                "command": command,
            }
        ).model_dump(mode="json")
    return summary


def view(
    db: Session, item: ExcelImport, *, offset: int = 0, limit: int = 100
) -> ImportView:
    # Original input is exposed only to its uploader; staged pages retain stable row identities and Excel numbering.
    staged = repository.rows(db, item.id, offset=offset, limit=limit)
    results = []
    for row in staged:
        validation = StagedValidation.model_validate(row.validation)
        results.append(
            RowResult(
                id=row.id,
                row_number=row.row_number,
                original=row.original,
                values=row.values,
                **validation.model_dump(exclude={"command"}),
            )
        )
    return ImportView(
        id=item.id,
        glossary_id=item.glossary_id,
        uploaded_by=item.uploaded_by,
        filename=item.filename,
        status=item.status,
        uploaded_at=item.created_at,
        expires_at=item.expires_at,
        committed_at=item.committed_at,
        row_version=item.row_version,
        summary=ImportSummary.model_validate(item.summary),
        rows=results,
        offset=offset,
        limit=limit,
        commit_result=CommitResult.model_validate(item.result) if item.result else None,
    )


def save_validation(item: ExcelImport, summary: ImportSummary) -> None:
    # Validation state belongs to the temporary session, never to Business Term rows.
    item.summary = summary.model_dump()
    item.status = "invalid" if summary.invalid or summary.conflict else "ready"


def stage(
    db: Session, glossary_id: int, actor: User, filename: str, content: bytes
) -> ExcelImport:
    # Complete parsing and validation stage only JSON proposals; original workbooks are never persisted.
    glossary, _ = access(db, glossary_id, actor)
    require_resource_contribution(db, actor, glossary, CA.IMPORT)
    if not filename.lower().endswith(".xlsx"):
        raise HTTPException(
            422, {"code": "file_type", "message": "Select an .xlsx workbook."}
        )
    settings = excel_settings()
    # Serialize admissions across users and workers so concurrent uploads cannot exceed temporary storage quotas.
    lock_transaction(db.connection(), "glossary_excel_import_capacity")
    active = ExcelImport.expires_at > now()
    total = db.scalar(select(func.count()).select_from(ExcelImport).where(active)) or 0
    personal = (
        db.scalar(
            select(func.count())
            .select_from(ExcelImport)
            .where(active, ExcelImport.uploaded_by == actor.id)
        )
        or 0
    )
    if (
        total >= settings.max_sessions_global
        or personal >= settings.max_sessions_per_user
    ):
        raise HTTPException(
            429,
            "Temporary workbook capacity is full; delete an import or wait for expiry",
            headers={"Retry-After": "60"},
        )
    parsed = parse_workbook(content, glossary.id, settings)
    set_audit_actor(db, actor)
    repository.purge(db, now(), limit=100)
    item = ExcelImport(
        id=str(uuid4()),
        glossary_id=glossary.id,
        uploaded_by=actor.id,
        filename=sanitize_filename(filename),
        content_hash=hashlib.sha256(content).hexdigest(),
        status="ready",
        expires_at=now() + timedelta(hours=excel_settings().session_hours),
        summary={},
    )
    db.add(item)
    staged = [
        ExcelImportRow(
            import_id=item.id,
            row_number=number,
            original=dict(values),
            values=dict(values),
            validation={},
        )
        for number, values in parsed
    ]
    db.flush()
    save_validation(item, validate(db, glossary, actor, staged))
    repository.insert_rows(db, staged)
    db.commit()
    return item


def check_version(item: ExcelImport, expected: int | None) -> None:
    # Remediation and commit use the same ETag contract as ordinary Marketplace mutations.
    if expected is None:
        raise HTTPException(428, "If-Match with the import ETag is required")
    if expected != item.row_version:
        raise HTTPException(412, "Excel import was changed by someone else")


def remediate(
    db: Session,
    glossary_id: int,
    import_id: str,
    row_id: int,
    patch: RowPatch,
    actor: User,
    expected: int | None,
) -> ExcelImport:
    # Revalidating the entire bounded workbook catches dependent duplicate-name issues in other rows too.
    glossary, item = access(db, glossary_id, actor, import_id, lock=True)
    assert item is not None
    if item.status == "committed":
        raise HTTPException(409, "Committed imports cannot be edited")
    require_resource_contribution(db, actor, glossary, CA.IMPORT)
    check_version(item, expected)
    set_audit_actor(db, actor)
    staged = repository.rows(db, item.id)
    row = next((row for row in staged if row.id == row_id), None)
    if row is None:
        raise HTTPException(404, "Import row not found")
    values = dict(row.values)
    for key, value in patch.model_dump(exclude_unset=True).items():
        values[key] = (
            json.dumps(value, ensure_ascii=False)
            if key == "properties" and value is not None
            else value
        )
    # Remediation must not grow a bounded upload into an unbounded staged payload.
    resolved_bytes = sum(
        len(value.encode("utf-8"))
        for staged_row in staged
        for value in (values if staged_row.id == row.id else staged_row.values).values()
        if value is not None
    )
    if resolved_bytes > excel_settings().max_resolved_bytes:
        raise HTTPException(413, "Workbook exceeds the configured resolved text limit")
    row.values = values
    save_validation(item, validate(db, glossary, actor, staged))
    item.row_version += 1
    db.commit()
    return item


def commit(
    db: Session, glossary_id: int, import_id: str, actor: User, expected: int | None
) -> CommitResult:
    # Lock the session first, then the glossary/range of terms so independent workers cannot double-commit the proposal.
    glossary, item = access(db, glossary_id, actor, import_id, lock=True)
    assert item is not None
    if item.status == "committed":
        return CommitResult.model_validate(item.result)
    require_resource_contribution(db, actor, glossary, CA.IMPORT)
    check_version(item, expected)
    refreshed = db.scalar(
        select(Glossary)
        .where(Glossary.id == glossary.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if refreshed is None:
        raise HTTPException(404, "Glossary not found")
    glossary = refreshed
    glossary_service.require_manage(db, glossary, actor)
    set_audit_actor(db, actor)
    staged = repository.rows(db, item.id)
    summary = validate(db, glossary, actor, staged, lock=True, committing=True)
    save_validation(item, summary)
    if summary.invalid or summary.conflict:
        item.row_version += 1
        db.commit()
        raise HTTPException(
            409,
            {
                "code": "validation_failed",
                "message": "Import has blocking errors or concurrent changes; no terms were changed.",
                "summary": summary.model_dump(),
                "row_version": item.row_version,
            },
        )
    created: list[int] = []
    updated: list[int] = []
    unchanged: list[int] = []
    try:
        set_audit_actor(db, actor)
        for row in staged:
            planned = StagedValidation.model_validate(row.validation)
            outcome = planned.outcome
            if outcome == "unchanged":
                assert planned.term_id is not None
                unchanged.append(planned.term_id)
                continue
            data = planned.command
            assert data is not None
            if outcome == "new":
                term = terms.create_term(db, data, actor, commit=False)
                created.append(term.id)
            else:
                term_id = planned.term_id
                assert term_id is not None
                term = db.get(BusinessTerm, term_id)
                assert term is not None
                writing = WorkingRevisionWrite(
                    name=data.name,
                    definition=data.definition,
                    properties=data.properties,
                    business_term_owner_id=data.business_term_owner_id
                    if data.business_term_owner_id != term.business_term_owner_id
                    else None,
                    change_reason=f"Excel import {item.id}",
                )
                term = terms.save_working_revision(
                    db, term.id, writing, actor, term.row_version, commit=False
                )
                if data.status == "published" and term.working_revision_id:
                    terms.publish_working_revision(
                        db,
                        term.id,
                        term.working_revision_id,
                        actor,
                        term.row_version,
                        commit=False,
                    )
                elif (
                    data.status == "draft"
                    and term.published_revision_id
                    and not term.working_revision_id
                ):
                    terms.ensure_working_revision(
                        db, term, actor, f"Excel import {item.id}"
                    )
                updated.append(term.id)
        if item.expires_at <= now():
            raise HTTPException(
                410, "The import expired before commit; no terms were changed."
            )
        # A normal immutable audit receipt survives temporary-session cleanup without retaining workbook content.
        identifiers = {"created": created, "updated": updated, "unchanged": unchanged}
        digest = hashlib.sha256(
            json.dumps(identifiers, sort_keys=True).encode()
        ).hexdigest()
        # The importer is a business event on its Glossary; the writer joins this transaction.
        receipt = write_audit_event(
            db,
            AuditEvent(
                category="business",
                operation="import",
                subjects=(AuditSubject("glossary", str(glossary.id), "primary"),),
                object_type="glossary_excel_import_commit",
                object_id=item.id,
                source="import",
                description=f"Committed glossary {glossary.id} Excel import {item.id}; created={len(created)}, updated={len(updated)}, unchanged={len(unchanged)}; target digest={digest}; sample IDs={json.dumps({key: ids[:20] for key, ids in identifiers.items()})}",
                metadata={
                    "import_id": item.id,
                    "created_count": len(created),
                    "updated_count": len(updated),
                    "unchanged_count": len(unchanged),
                    "target_digest": digest,
                },
            ),
            actor=actor,
        )
        result = CommitResult(
            import_id=item.id,
            audit_reference=f"audit_record:{receipt.id}",
            created=len(created),
            updated=len(updated),
            unchanged=len(unchanged),
            created_ids=created,
            updated_ids=updated,
            unchanged_ids=unchanged,
        )
        item.status, item.committed_at, item.result = (
            "committed",
            now(),
            result.model_dump(mode="json"),
        )
        db.commit()
        return result
    except Exception as error:
        db.rollback()
        if not isinstance(error, (IntegrityError, OperationalError, StaleDataError)):
            raise
        raise HTTPException(
            409,
            {
                "code": "commit_conflict",
                "message": "Import could not be committed; all term changes were rolled back. Review current state and retry.",
            },
        ) from None


def error_report(db: Session, item: ExcelImport) -> bytes:
    # Preserve original row positions and raw values; generating a clean workbook neutralizes every diagnostic string.
    staged = repository.rows(db, item.id)
    output: list[CellValues] = []
    errors = []
    for row in staged:
        while len(output) < row.row_number - 2:
            output.append({})
        output.append(row.original)
        for error in StagedValidation.model_validate(row.validation).issues:
            field = error.field or ""
            errors.append(
                (
                    row.row_number,
                    field,
                    error.code,
                    row.values.get(field) or "",
                    error.message,
                )
            )
    return build_workbook(item.glossary_id, output, errors=errors)
