"""Application Issue reads reuse governed projections and private evidence delivery."""

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.authorization.principal import ApplicationPrincipal
from app.core.database.expressions import catalogue_text
from app.data_issues import service
from app.data_issues.model import DataIssue, DataIssueEvidence
from app.external_applications import issue_scope
from app.external_applications.catalog_schemas import ApplicationSearch
from app.external_applications.issue_schemas import (
    ApplicationEvidencePage,
    ApplicationIssueFilters,
    ApplicationIssuePage,
)


def list_issues(
    db: Session, actor: ApplicationPrincipal, filters: ApplicationIssueFilters
) -> ApplicationIssuePage:
    # Scope and literal text filters run in SQL before totals and paging.
    issue_scope.authorize(db, actor, "issue_read")
    query = select(DataIssue).where(issue_scope.visible_issues(actor))
    for name in ("status", "category", "severity", "priority"):
        value = getattr(filters, name)
        if value is not None:
            query = query.where(getattr(DataIssue, name) == value)
    if filters.search.strip():
        query = query.where(
            or_(
                catalogue_text(DataIssue.title).contains(
                    filters.search.strip(), autoescape=True
                ),
                catalogue_text(DataIssue.description).contains(
                    filters.search.strip(), autoescape=True
                ),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.options(selectinload(DataIssue.subjects))
        .order_by(DataIssue.id)
        .offset(filters.offset)
        .limit(filters.limit)
        .execution_options(populate_existing=True)
    )
    return ApplicationIssuePage(
        domain_id=actor.domain_id,
        total=total,
        offset=filters.offset,
        limit=filters.limit,
        items=[service.issue_list_item(db, actor, row) for row in rows],
    )


def list_evidence(
    db: Session, actor: ApplicationPrincipal, issue_id: int, filters: ApplicationSearch
) -> ApplicationEvidencePage:
    # Issue visibility alone does not grant access to evidence referencing a private draft.
    service.checked_issue(db, actor, issue_id)
    query = select(DataIssueEvidence).where(
        DataIssueEvidence.issue_id == issue_id, issue_scope.visible_evidence(actor)
    )
    if filters.search.strip():
        query = query.where(
            catalogue_text(DataIssueEvidence.explanation).contains(
                filters.search.strip(), autoescape=True
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(DataIssueEvidence.id)
        .offset(filters.offset)
        .limit(filters.limit)
        .execution_options(populate_existing=True)
    )
    return ApplicationEvidencePage(
        issue_id=issue_id,
        domain_id=actor.domain_id,
        total=total,
        offset=filters.offset,
        limit=filters.limit,
        items=[service._evidence_read(row) for row in rows],
    )


def attachment(
    db: Session, actor: ApplicationPrincipal, issue_id: int, evidence_id: int
):
    # Retained files use the same path and content validation as human downloads.
    from app.data_issues.attachments import download_file

    service.checked_issue(db, actor, issue_id)
    row = db.scalar(
        select(DataIssueEvidence)
        .where(
            DataIssueEvidence.id == evidence_id,
            DataIssueEvidence.issue_id == issue_id,
            issue_scope.visible_evidence(actor),
        )
        .execution_options(populate_existing=True)
    )
    if row is None or row.attachment_ref is None:
        raise HTTPException(404, "Evidence attachment not found")
    return download_file(
        row.attachment_ref, row.attachment_filename, row.attachment_media_type
    )
