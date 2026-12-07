"""Bulk readable content snapshots and temporary row queries; callers own all transactions."""

import json
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.glossaries.excel.model import ExcelImport, ExcelImportRow
from app.glossaries.excel.settings import ExcelSettings
from app.glossaries.excel.workbook import fail
from app.users.model import User


@dataclass
class ContentSnapshot:
    # Retain both revision pointers for duplicate detection; choose working content only for authorized editors.
    terms: dict[int, BusinessTerm]
    revisions: dict[int, BusinessTermRevision]
    properties: dict[int, list[dict[str, str]]]
    owners: dict[int, User]


def snapshot(
    db: Session, glossary_id: int, settings: ExcelSettings, *, lock: bool = False
) -> ContentSnapshot:
    # Whole-glossary reads have a deliberate bound and never silently export only the current UI page.
    statement = (
        select(BusinessTerm)
        .where(
            BusinessTerm.glossary_id == glossary_id,
            BusinessTerm.referenced_business_concept_id.is_(None),
        )
        .order_by(BusinessTerm.id)
        .limit(settings.max_rows + 1)
    )
    if lock:
        statement = statement.with_for_update(of=BusinessTerm).execution_options(
            populate_existing=True
        )
    terms = {row.id: row for row in db.scalars(statement)}
    if len(terms) > settings.max_rows:
        fail(
            "glossary_row_limit",
            "Glossary exceeds the configured Excel row limit; increase the deployment limit rather than exporting a partial glossary.",
            413,
        )
    revision_ids = {
        identity
        for term in terms.values()
        for identity in (term.working_revision_id, term.published_revision_id)
        if identity is not None
    }
    revision_query = select(BusinessTermRevision).where(
        BusinessTermRevision.id.in_(revision_ids)
    )
    if lock:
        # Locking reads see revisions committed after the request's first consistent read.
        revision_query = revision_query.with_for_update().execution_options(
            populate_existing=True
        )
    revisions = (
        {row.id: row for row in db.scalars(revision_query)} if revision_ids else {}
    )
    properties: dict[int, list[dict[str, str]]] = {
        identity: [] for identity in revision_ids
    }
    size = sum(
        len(row.name.encode()) + len(row.definition.encode())
        for row in revisions.values()
    )
    if revision_ids:
        property_query = select(BusinessTermRevisionProperty).where(
            BusinessTermRevisionProperty.revision_id.in_(revision_ids)
        )
        property_query = property_query.order_by(
            BusinessTermRevisionProperty.revision_id,
            BusinessTermRevisionProperty.ordinal,
        )
        if lock:
            property_query = property_query.with_for_update().execution_options(
                populate_existing=True
            )
        for row in db.scalars(property_query.execution_options(yield_per=500)):
            size += len(row.name.encode()) + len(row.value.encode())
            if size > settings.max_expanded_bytes:
                fail(
                    "glossary_size_limit",
                    "Glossary content exceeds the configured Excel processing limit.",
                    413,
                )
            properties[row.revision_id].append({"name": row.name, "value": row.value})
    if size > settings.max_expanded_bytes:
        fail(
            "glossary_size_limit",
            "Glossary content exceeds the configured Excel processing limit.",
            413,
        )
    owner_ids = {term.business_term_owner_id for term in terms.values()}
    owner_query = select(User).where(User.id.in_(owner_ids))
    if lock:
        owner_query = owner_query.with_for_update().execution_options(
            populate_existing=True
        )
    owners = {row.id: row for row in db.scalars(owner_query)} if owner_ids else {}
    return ContentSnapshot(terms, revisions, properties, owners)


def email_users(
    db: Session, emails: set[str], *, lock: bool = False
) -> dict[str, list[User]]:
    # Email is not unique in the current user model; collect every match so ambiguity is a blocking error.
    found: dict[str, list[User]] = {email: [] for email in emails}
    ordered = sorted(emails)
    for offset in range(0, len(ordered), 500):
        statement = select(User).where(
            func.lower(func.trim(User.email)).in_(ordered[offset : offset + 500])
        )
        if lock:
            statement = statement.with_for_update().execution_options(
                populate_existing=True
            )
        for row in db.scalars(statement):
            found.setdefault(row.email.strip().lower(), []).append(row)
    return found


def rows(
    db: Session, import_id: str, *, offset: int = 0, limit: int | None = None
) -> list[ExcelImportRow]:
    # Row IDs stay stable across remediation, while original Excel row numbers remain available for error reports.
    statement = (
        select(ExcelImportRow)
        .where(ExcelImportRow.import_id == import_id)
        .order_by(ExcelImportRow.row_number)
        .offset(offset)
    )
    if limit is not None:
        statement = statement.limit(limit)
    return list(db.scalars(statement))


def purge(db: Session, now: datetime, limit: int = 500) -> int:
    # Delete expired temporary payloads in bounded batches; permanent term and audit history is independent.
    identities = list(
        db.scalars(
            select(ExcelImport.id)
            .where(ExcelImport.expires_at <= now)
            .order_by(ExcelImport.expires_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    if identities:
        db.execute(delete(ExcelImport).where(ExcelImport.id.in_(identities)))
    return len(identities)


def insert_rows(db: Session, staged: list[ExcelImportRow]) -> None:
    # The parent session audits the upload manifest; temporary cell payloads insert in bounded batches without per-row identity reads.
    batch = []
    size = 0
    for row in staged:
        encoded = len(
            json.dumps(
                [row.original, row.values, row.validation], ensure_ascii=False
            ).encode()
        )
        if batch and (len(batch) >= 100 or size + encoded > 512 * 1024):
            db.execute(insert(ExcelImportRow), batch)
            batch, size = [], 0
        batch.append(
            {
                "import_id": row.import_id,
                "row_number": row.row_number,
                "original": row.original,
                "values": row.values,
                "validation": row.validation,
                "created_at": row.created_at,
                "updated_at": row.updated_at,
            }
        )
        size += encoded
    if batch:
        db.execute(insert(ExcelImportRow), batch)
