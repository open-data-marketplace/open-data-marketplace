"""Business-readable semantic documents for Data Issues."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data_issues.model import DataIssue, DataIssueSubject
from app.domains.model import Domain

from .text import plain

# Stable headings keep embeddings comparable across issues and re-index runs.
SUBJECT_LABELS = {
    "asset": "Data Asset",
    "data_product": "Data Product",
    "business_term": "Business Term",
    "glossary": "Glossary",
    "data_domain": "Data Domain",
    "application_domain": "Application Domain",
    "source_system": "Source System",
    "use_case": "Use Case",
}
CATEGORY_LABELS = {
    "QUALITY": "Data quality",
    "COVERAGE": "Coverage",
    "SEMANTICS": "Semantics",
    "GOVERNANCE": "Governance",
    "PRODUCT_CONTRACT": "Product contract",
    "ACCESS": "Access",
}
MAX_SUBJECTS = 25


@dataclass(frozen=True)
class IssueSubjectLabel:
    role: str
    subject_type: str
    name: str


@dataclass(frozen=True)
class IssueSemanticSource:
    """Only the issue facts that describe its business meaning, never identities or audit data."""

    title: str
    description: str
    observed_outcome: str | None
    expected_outcome: str | None
    business_impact: str | None
    category: str | None
    quality_dimension: str | None
    non_quality_issue_type: str | None
    domain_name: str | None
    subjects: tuple[IssueSubjectLabel, ...]
    remediation_approach: str | None
    resolution_summary: str | None
    verification_notes: str | None


def humanize(value: str) -> str:
    # Enum codes become sentence-style business wording.
    return value.replace("_", " ").lower().capitalize()


def issue_type_label(
    category: str | None, quality_dimension: str | None, other_type: str | None
) -> str | None:
    """Describe the kind of concern the way a reporter would classify it."""
    parts = [CATEGORY_LABELS.get(category or "")]
    if category == "QUALITY" and quality_dimension:
        parts.append(humanize(quality_dimension))
    elif other_type:
        parts.append(humanize(other_type))
    return ", ".join(part for part in parts if part) or None


def _section(heading: str, value: str | None) -> list[str]:
    # Empty sections are omitted so absent facts never become boilerplate.
    text = plain(value or "")
    return [f"{heading}:", text, ""] if text else []


def _subject_lines(
    subjects: tuple[IssueSubjectLabel, ...], roles: set[str]
) -> list[str]:
    return [
        f"{SUBJECT_LABELS[item.subject_type]}: {plain(item.name)}"
        for item in subjects
        if item.role in roles
        and item.subject_type in SUBJECT_LABELS
        and plain(item.name)
    ]


def build_core_text(source: IssueSemanticSource) -> str:
    """Full document: the problem first, the affected context next, the outcome last."""
    title = plain(source.title)
    # Free-text searches may arrive without a title; the document then starts at the problem.
    lines = [f"Data Issue: {title}", ""] if title else []
    lines += _section("Problem", source.description)
    lines += _section("Observed outcome", source.observed_outcome)
    lines += _section("Expected outcome", source.expected_outcome)
    lines += _section(
        "Issue type",
        issue_type_label(
            source.category, source.quality_dimension, source.non_quality_issue_type
        ),
    )
    lines += _section("Affected domain", source.domain_name)
    affected = _subject_lines(source.subjects, {"PRIMARY", "AFFECTED"})
    if affected:
        lines += ["Affected entity:", *affected, ""]
    root = _subject_lines(source.subjects, {"ROOT_CAUSE"})
    if root:
        lines += ["Root cause entity:", *root, ""]
    lines += _section("Business impact", source.business_impact)
    lines += _section("Remediation approach", source.remediation_approach)
    lines += _section("Resolution", source.resolution_summary)
    lines += _section("Verification notes", source.verification_notes)
    return "\n".join(lines).strip()


def build_context_text(source: IssueSemanticSource) -> str:
    """Compact document that favours where the issue occurs over how it was described."""
    lines = [f"Data Issue: {plain(source.title)}"]
    kind = issue_type_label(
        source.category, source.quality_dimension, source.non_quality_issue_type
    )
    if kind:
        lines.append(f"Issue type: {kind}")
    if plain(source.domain_name or ""):
        lines.append(f"Domain: {plain(source.domain_name or '')}")
    lines += _subject_lines(source.subjects, {"PRIMARY", "AFFECTED", "ROOT_CAUSE"})
    return "\n".join(lines)


def subject_names(
    db: Session, subjects: list[DataIssueSubject]
) -> list[IssueSubjectLabel]:
    """Resolve readable subject labels with one lookup per subject type."""
    from app.data_issues.service import TARGET_MODELS, _subject_pair

    by_type: dict[str, list[int]] = {}
    pairs: list[tuple[str, str, int]] = []
    for row in sorted(subjects, key=lambda item: item.id)[:MAX_SUBJECTS]:
        kind, identity = _subject_pair(row)
        if kind in SUBJECT_LABELS:
            by_type.setdefault(kind, []).append(identity)
            pairs.append((row.role, kind, identity))
    names: dict[tuple[str, int], str] = {}
    for kind, identifiers in by_type.items():
        model = TARGET_MODELS[kind]
        for identity, name in db.execute(
            select(model.id, model.name).where(model.id.in_(identifiers))
        ):
            names[(kind, identity)] = name
    return [
        IssueSubjectLabel(role, kind, names[(kind, identity)])
        for role, kind, identity in pairs
        if (kind, identity) in names
    ]


def load_source(
    db: Session, issue: DataIssue
) -> tuple[IssueSemanticSource, list[datetime]]:
    """Gather the semantic facts and the timestamps that make them fresh."""
    domain = db.get(Domain, issue.data_domain_id)
    stamps = [issue.updated_at]
    if domain is not None:
        stamps.append(domain.updated_at)
    subjects = list(
        db.scalars(
            select(DataIssueSubject).where(DataIssueSubject.issue_id == issue.id)
        )
    )
    stamps.extend(row.updated_at for row in subjects)
    return (
        IssueSemanticSource(
            title=issue.title,
            description=issue.description,
            observed_outcome=issue.observed_outcome,
            expected_outcome=issue.expected_state,
            business_impact=issue.business_impact,
            category=issue.category,
            quality_dimension=issue.quality_dimension,
            non_quality_issue_type=issue.non_quality_issue_type,
            domain_name=domain.name if domain is not None else None,
            subjects=tuple(subject_names(db, subjects)),
            remediation_approach=issue.remediation_approach,
            resolution_summary=issue.resolution_summary,
            verification_notes=issue.verification_notes,
        ),
        stamps,
    )
