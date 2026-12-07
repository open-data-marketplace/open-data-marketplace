"""Data Issue identities, catalogue subjects, work, quality evidence and history."""

import hashlib
import json
from datetime import datetime
from typing import Literal
from uuid import uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    UniqueConstraint,
    event,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import PRECISE_DATETIME, Base
from app.core.database.types import JSON, String, Text

QUALITY_FAILURE_OUTCOMES = frozenset({"fail", "error"})


def new_issue_reference() -> str:
    # A random identifier avoids a shared counter while the unique key rejects collisions.
    return f"DI-{uuid4().hex.upper()}"


def quality_fingerprint(check_id: int, asset_id: int, scope: object) -> tuple[str, str]:
    # Canonical JSON keeps recurring conditions stable across execution attempts.
    canonical = json.dumps(
        scope, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    identity = json.dumps(
        [check_id, asset_id, json.loads(canonical)],
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(identity.encode()).hexdigest(), canonical


class DataIssue(Base):
    """One governed issue, accountable to a Data Domain."""

    __tablename__ = "data_issue"
    __table_args__ = (
        UniqueConstraint("reference", name="uq_data_issue_reference"),
        UniqueConstraint("id", "reference", name="uq_data_issue_identity_snapshot"),
        UniqueConstraint(
            "id", "current_revision_id", name="uq_data_issue_current_revision"
        ),
        ForeignKeyConstraint(
            ["id", "current_revision_id"],
            ["data_issue_revision.issue_id", "data_issue_revision.id"],
            name="fk_data_issue_current_revision",
            ondelete="RESTRICT",
            use_alter=True,
        ),
        CheckConstraint("row_version > 0", name="ck_data_issue_version"),
        CheckConstraint(
            "CHAR_LENGTH(remediation_approach) <= 1000",
            name="ck_data_issue_remediation_approach_length",
        ),
        CheckConstraint(
            "has_dependencies IN (0, 1)", name="ck_data_issue_has_dependencies"
        ),
        CheckConstraint(
            "CHAR_LENGTH(dependency_description) <= 1000",
            name="ck_data_issue_dependency_description_length",
        ),
        CheckConstraint(
            "CHAR_LENGTH(planning_notes) <= 1000",
            name="ck_data_issue_planning_notes_length",
        ),
        CheckConstraint(
            "CHAR_LENGTH(verification_notes) <= 1000",
            name="ck_data_issue_verification_notes_length",
        ),
        CheckConstraint(
            "CHAR_LENGTH(verification_comments) <= 1000",
            name="ck_data_issue_verification_comments_length",
        ),
        Index("ix_data_issue_status", "status"),
        Index("ix_data_issue_owner", "owner_id"),
        Index("ix_data_issue_domain", "data_domain_id"),
        Index("ix_data_issue_priority", "priority"),
        Index("ix_data_issue_target_at", "target_at"),
        Index("ix_data_issue_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    reference: Mapped[str] = mapped_column(
        String(35, collation="C"), nullable=False, default=new_issue_reference
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    observed_outcome: Mapped[str | None] = mapped_column(Text)
    expected_state: Mapped[str | None] = mapped_column(Text)
    business_impact: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(
        Enum(
            "QUALITY",
            "COVERAGE",
            "SEMANTICS",
            "GOVERNANCE",
            "PRODUCT_CONTRACT",
            "ACCESS",
            name="data_issue_category",
            validate_strings=True,
        ),
        nullable=True,
    )
    quality_dimension: Mapped[str | None] = mapped_column(
        Enum(
            "COMPLETENESS",
            "ACCURACY",
            "CONSISTENCY",
            "VALIDITY",
            "TIMELINESS",
            "UNIQUENESS",
            "INTEGRITY",
            "AVAILABILITY",
            "OTHER",
            name="data_issue_quality_dimension",
            validate_strings=True,
        )
    )
    non_quality_issue_type: Mapped[str | None] = mapped_column(
        Enum(
            "BUSINESS_TERM",
            "DATA_ASSET",
            "DATA_PRODUCT",
            "DATA_USE",
            "METADATA",
            "OWNERSHIP",
            "ACCESS",
            "OTHER",
            name="data_issue_non_quality_type",
            validate_strings=True,
        )
    )
    status: Mapped[str] = mapped_column(
        Enum(
            "NEW",
            "TRIAGE",
            "PLANNED",
            "IN_PROGRESS",
            "VERIFICATION",
            "CLOSED",
            name="data_issue_status",
            validate_strings=True,
        ),
        nullable=False,
        default="NEW",
        server_default="NEW",
    )
    closure_outcome: Mapped[str | None] = mapped_column(
        Enum(
            "REMEDIATED",
            "DUPLICATE",
            "INVALID",
            "WITHDRAWN",
            "RISK_ACCEPTED",
            name="data_issue_closure_outcome",
            validate_strings=True,
        )
    )
    severity: Mapped[str] = mapped_column(
        Enum(
            "low",
            "medium",
            "high",
            "critical",
            name="data_issue_severity",
            validate_strings=True,
        ),
        nullable=False,
    )
    priority: Mapped[str] = mapped_column(
        Enum(
            "low",
            "medium",
            "high",
            "critical",
            name="data_issue_priority",
            validate_strings=True,
        ),
        nullable=False,
    )
    data_domain_id: Mapped[int] = mapped_column(
        ForeignKey("domain.id", name="fk_data_issue_domain", ondelete="RESTRICT"),
        nullable=False,
    )
    owner_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_data_issue_owner", ondelete="RESTRICT")
    )
    # A reporting suggestion never grants confirmed issue accountability.
    suggested_assignee_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id", name="fk_data_issue_suggested_assignee", ondelete="SET NULL"
        ),
        index=True,
    )
    reporter_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_data_issue_reporter", ondelete="RESTRICT"),
        index=True,
    )
    origin: Mapped[str] = mapped_column(
        Enum(
            "MANUAL",
            "DQ_MONITORING",
            "API",
            "IMPORT",
            name="data_issue_origin",
            validate_strings=True,
        ),
        nullable=False,
    )
    root_cause: Mapped[str | None] = mapped_column(Text)
    acceptance_criteria: Mapped[str | None] = mapped_column(Text)
    resolution_summary: Mapped[str | None] = mapped_column(Text)
    # Proposed remediation stays separate from completed resolution and operational blocking.
    remediation_approach: Mapped[str | None] = mapped_column(Text)
    responsible_team_name: Mapped[str | None] = mapped_column(String(255))
    has_dependencies: Mapped[bool | None] = mapped_column(Boolean)
    dependency_description: Mapped[str | None] = mapped_column(Text)
    planning_notes: Mapped[str | None] = mapped_column(Text)
    target_at: Mapped[datetime | None] = mapped_column(DateTime)
    blocked_reason: Mapped[str | None] = mapped_column(Text)
    verification_result: Mapped[Literal["PASSED", "FAILED"] | None] = mapped_column(
        Enum(
            "PASSED",
            "FAILED",
            name="data_issue_verification_result",
            validate_strings=True,
        )
    )
    verification_method: Mapped[
        Literal[
            "DATA_QUALITY_CHECK",
            "DATA_COMPARISON",
            "MANUAL_VALIDATION",
            "BUSINESS_VALIDATION",
            "TECHNICAL_VALIDATION",
            "OTHER",
        ]
        | None
    ] = mapped_column(
        Enum(
            "DATA_QUALITY_CHECK",
            "DATA_COMPARISON",
            "MANUAL_VALIDATION",
            "BUSINESS_VALIDATION",
            "TECHNICAL_VALIDATION",
            "OTHER",
            name="data_issue_verification_method",
            validate_strings=True,
        )
    )
    verification_notes: Mapped[str | None] = mapped_column(Text)
    verification_comments: Mapped[str | None] = mapped_column(Text)
    verified_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_data_issue_verifier", ondelete="RESTRICT"),
        index=True,
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    closed_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_data_issue_closer", ondelete="RESTRICT"),
        index=True,
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    duplicate_of_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "data_issue.id", name="fk_data_issue_duplicate", ondelete="RESTRICT"
        ),
        index=True,
    )
    # A related concern does not imply duplicate closure or change either issue's stage.
    related_issue_id: Mapped[int | None] = mapped_column(
        ForeignKey("data_issue.id", name="fk_data_issue_related", ondelete="RESTRICT"),
        index=True,
    )
    risk_accepted_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_data_issue_risk_actor", ondelete="RESTRICT"),
        index=True,
    )
    risk_acceptance_rationale: Mapped[str | None] = mapped_column(Text)
    risk_review_at: Mapped[datetime | None] = mapped_column(DateTime)
    row_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    current_revision_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    __mapper_args__ = {"version_id_col": row_version}

    subjects: Mapped[list["DataIssueSubject"]] = relationship(
        back_populates="issue", passive_deletes=True
    )
    actions: Mapped[list["DataIssueAction"]] = relationship(
        back_populates="issue", passive_deletes=True
    )
    quality_occurrences: Mapped[list["DataIssueQualityOccurrence"]] = relationship(
        back_populates="issue", passive_deletes=True
    )
    evidence: Mapped[list["DataIssueEvidence"]] = relationship(
        back_populates="issue",
        foreign_keys="DataIssueEvidence.issue_id",
        passive_deletes=True,
    )
    external_links: Mapped[list["DataIssueExternalLink"]] = relationship(
        back_populates="issue",
        foreign_keys="DataIssueExternalLink.issue_id",
        passive_deletes=True,
    )


SUBJECT_TARGETS = {
    "asset_id": "asset.id",
    "data_product_id": "data_product.id",
    "business_term_id": "business_term.id",
    "glossary_id": "glossary.id",
    "data_domain_id": "domain.id",
    "application_domain_id": "application_domain.id",
    "source_system_id": "source_system.id",
    "use_case_id": "use_case.id",
    "data_use_contract_id": "data_use_contract.id",
}


class DataIssueSubject(Base):
    """A typed catalogue identity involved in an issue."""

    __tablename__ = "data_issue_subject"
    __table_args__ = (
        CheckConstraint(
            " + ".join(f"({name} IS NOT NULL)" for name in SUBJECT_TARGETS) + " = 1",
            name="ck_data_issue_subject_one_target",
        ),
        UniqueConstraint("primary_issue_id", name="uq_data_issue_subject_primary"),
        *(
            UniqueConstraint(
                "issue_id", "role", name, name=f"uq_data_issue_subject_{name}"
            )
            for name in SUBJECT_TARGETS
        ),
        *(Index(f"ix_data_issue_subject_{name}", name) for name in SUBJECT_TARGETS),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    issue_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_issue.id", name="fk_data_issue_subject_issue", ondelete="RESTRICT"
        ),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(
        Enum(
            "PRIMARY",
            "AFFECTED",
            "ROOT_CAUSE",
            name="data_issue_subject_role",
            validate_strings=True,
        ),
        nullable=False,
    )
    # MySQL permits many NULLs in a unique index but only one populated primary key.
    primary_issue_id: Mapped[int | None] = mapped_column(
        BigInteger,
        Computed(
            "CASE WHEN role = 'PRIMARY' THEN issue_id ELSE NULL END", persisted=True
        ),
    )
    asset_id: Mapped[int | None] = mapped_column(
        ForeignKey("asset.id", name="fk_data_issue_subject_asset", ondelete="RESTRICT")
    )
    data_product_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "data_product.id", name="fk_data_issue_subject_product", ondelete="RESTRICT"
        )
    )
    business_term_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "business_term.id", name="fk_data_issue_subject_term", ondelete="RESTRICT"
        )
    )
    glossary_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "glossary.id", name="fk_data_issue_subject_glossary", ondelete="RESTRICT"
        )
    )
    data_domain_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "domain.id", name="fk_data_issue_subject_domain", ondelete="RESTRICT"
        )
    )
    application_domain_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "application_domain.id",
            name="fk_data_issue_subject_application_domain",
            ondelete="RESTRICT",
        )
    )
    source_system_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "source_system.id", name="fk_data_issue_subject_source", ondelete="RESTRICT"
        )
    )
    use_case_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "use_case.id", name="fk_data_issue_subject_use_case", ondelete="RESTRICT"
        )
    )
    data_use_contract_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "data_use_contract.id",
            name="fk_data_issue_subject_contract",
            ondelete="RESTRICT",
        )
    )
    issue: Mapped[DataIssue] = relationship(back_populates="subjects")


class DataIssueAction(Base):
    """An assigned piece of remediation work with its own version."""

    __tablename__ = "data_issue_action"
    __table_args__ = (
        UniqueConstraint("issue_id", "id", name="uq_data_issue_action_issue_id"),
        CheckConstraint("row_version > 0", name="ck_data_issue_action_version"),
        CheckConstraint(
            "assigned_to_id IS NULL OR assigned_team_name IS NULL",
            name="ck_data_issue_action_single_assignee",
        ),
        Index("ix_data_issue_action_assignee_status", "assigned_to_id", "status"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    issue_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_issue.id", name="fk_data_issue_action_issue", ondelete="CASCADE"
        ),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    assigned_to_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id", name="fk_data_issue_action_assignee", ondelete="RESTRICT"
        )
    )
    # A local team label does not create a team catalogue or assign a named person.
    assigned_team_name: Mapped[str | None] = mapped_column(String(255))
    application_domain_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "application_domain.id",
            name="fk_data_issue_action_application_domain",
            ondelete="RESTRICT",
        ),
        index=True,
    )
    status: Mapped[str] = mapped_column(
        Enum(
            "TODO",
            "IN_PROGRESS",
            "BLOCKED",
            "DONE",
            "CANCELLED",
            name="data_issue_action_status",
            validate_strings=True,
        ),
        nullable=False,
        default="TODO",
        server_default="TODO",
    )
    target_at: Mapped[datetime | None] = mapped_column(DateTime)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    completion_summary: Mapped[str | None] = mapped_column(Text)
    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    row_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    __mapper_args__ = {"version_id_col": row_version}
    issue: Mapped[DataIssue] = relationship(back_populates="actions")


class DataIssueQualityCondition(Base):
    """The lockable identity of a recurring check failure in one scope."""

    __tablename__ = "data_issue_quality_condition"
    __table_args__ = (
        UniqueConstraint("fingerprint", name="uq_data_issue_condition_fingerprint"),
        Index("ix_data_issue_condition_check_asset", "check_id", "asset_id"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    check_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_quality_check.id",
            name="fk_data_issue_condition_check",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    asset_id: Mapped[int] = mapped_column(
        ForeignKey(
            "asset.id", name="fk_data_issue_condition_asset", ondelete="RESTRICT"
        ),
        nullable=False,
    )
    fingerprint: Mapped[str] = mapped_column(String(64, collation="C"), nullable=False)
    scope_json: Mapped[str] = mapped_column(Text, nullable=False)
    active_issue_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "data_issue.id",
            name="fk_data_issue_condition_active_issue",
            ondelete="RESTRICT",
        ),
        index=True,
    )


class DataIssueQualityOccurrence(Base):
    """An existing check observation attached once to an issue."""

    __tablename__ = "data_issue_quality_occurrence"
    __table_args__ = (
        UniqueConstraint(
            "issue_id", "result_id", name="uq_data_issue_occurrence_result"
        ),
        Index(
            "ix_data_issue_occurrence_condition_detected", "condition_id", "detected_at"
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    issue_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_issue.id", name="fk_data_issue_occurrence_issue", ondelete="CASCADE"
        ),
        nullable=False,
    )
    condition_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_issue_quality_condition.id",
            name="fk_data_issue_occurrence_condition",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    result_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_quality_result.id",
            name="fk_data_issue_occurrence_result",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    detected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    issue: Mapped[DataIssue] = relationship(back_populates="quality_occurrences")
    condition: Mapped[DataIssueQualityCondition] = relationship()


class DataIssueEvidence(Base):
    """A safe pointer to investigation, remediation or verification evidence."""

    __tablename__ = "data_issue_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["issue_id", "action_id"],
            ["data_issue_action.issue_id", "data_issue_action.id"],
            name="fk_data_issue_evidence_action_same_issue",
            ondelete="RESTRICT",
        ),
        Index("ix_data_issue_evidence_issue_created", "issue_id", "created_at"),
        CheckConstraint(
            "attachment_size_bytes >= 0",
            name="ck_data_issue_evidence_attachment_size",
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    issue_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_issue.id", name="fk_data_issue_evidence_issue", ondelete="CASCADE"
        ),
        nullable=False,
    )
    action_id: Mapped[int | None] = mapped_column(BigInteger)
    evidence_type: Mapped[str] = mapped_column(String(50), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    submitted_by: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id", name="fk_data_issue_evidence_submitter", ondelete="RESTRICT"
        ),
        index=True,
    )
    attachment_ref: Mapped[str | None] = mapped_column(String(512))
    attachment_filename: Mapped[str | None] = mapped_column(String(255))
    attachment_media_type: Mapped[str | None] = mapped_column(String(255))
    attachment_size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    external_url: Mapped[str | None] = mapped_column(String(2048))
    business_term_revision_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "business_term_revision.id",
            name="fk_data_issue_evidence_term_revision",
            ondelete="RESTRICT",
        ),
        index=True,
    )
    result_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "data_quality_result.id",
            name="fk_data_issue_evidence_result",
            ondelete="RESTRICT",
        ),
        index=True,
    )
    issue: Mapped[DataIssue] = relationship(
        back_populates="evidence", foreign_keys=[issue_id]
    )


class DataIssueExternalLink(Base):
    """An external work reference; synchronization is a separate concern."""

    __tablename__ = "data_issue_external_link"
    __table_args__ = (
        ForeignKeyConstraint(
            ["issue_id", "action_id"],
            ["data_issue_action.issue_id", "data_issue_action.id"],
            name="fk_data_issue_link_action_same_issue",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "issue_id",
            "external_system",
            "external_identifier",
            name="uq_data_issue_link_identity",
        ),
        Index("ix_data_issue_link_external", "external_system", "external_identifier"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    issue_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_issue.id", name="fk_data_issue_link_issue", ondelete="CASCADE"
        ),
        nullable=False,
    )
    action_id: Mapped[int | None] = mapped_column(BigInteger)
    external_system: Mapped[str] = mapped_column(String(100), nullable=False)
    external_identifier: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    sync_metadata: Mapped[object | None] = mapped_column(JSON)
    issue: Mapped[DataIssue] = relationship(
        back_populates="external_links", foreign_keys=[issue_id]
    )


class DataIssueEvent(Base):
    """An immutable issue timeline with actor and issue identity snapshots."""

    __tablename__ = "data_issue_event"
    __table_args__ = (
        Index("ix_data_issue_event_timeline", "issue_id", "occurred_at", "id"),
        # Retry lookup locks only this caller's creation history, not unrelated issue timelines.
        Index("ix_data_issue_event_actor", "actor_kind", "actor_id", "event_type"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # No FK: an authorized purge must not erase historical issue identity.
    issue_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    issue_reference: Mapped[str] = mapped_column(String(35), nullable=False)
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    previous_value: Mapped[object | None] = mapped_column(JSON)
    new_value: Mapped[object | None] = mapped_column(JSON)
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[int | None] = mapped_column(BigInteger)
    actor_name: Mapped[str | None] = mapped_column(String(255))
    occurred_at: Mapped[datetime] = mapped_column(PRECISE_DATETIME, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)


class DataIssueRevision(Base):
    """A complete, immutable issue state after one recorded change."""

    __tablename__ = "data_issue_revision"
    __table_args__ = (
        UniqueConstraint("issue_id", "id", name="uq_data_issue_revision_issue_id"),
        UniqueConstraint(
            "issue_id", "revision_number", name="uq_data_issue_revision_number"
        ),
        ForeignKeyConstraint(
            ["issue_id", "parent_revision_id"],
            ["data_issue_revision.issue_id", "data_issue_revision.id"],
            name="fk_data_issue_revision_parent",
            ondelete="RESTRICT",
        ),
        Index("ix_data_issue_revision_issue_number", "issue_id", "revision_number"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    issue_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_issue.id", name="fk_data_issue_revision_issue", ondelete="RESTRICT"
        ),
        nullable=False,
    )
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_revision_id: Mapped[int | None] = mapped_column(BigInteger)
    event_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "data_issue_event.id",
            name="fk_data_issue_revision_event",
            ondelete="SET NULL",
        )
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    snapshot: Mapped[object] = mapped_column(JSON, nullable=False)
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[int | None] = mapped_column(BigInteger)
    actor_name: Mapped[str | None] = mapped_column(String(255))
    change_type: Mapped[str] = mapped_column(String(50), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        PRECISE_DATETIME,
        nullable=False,
        server_default=text("(clock_timestamp() AT TIME ZONE 'UTC')"),
        sort_order=100,
    )
    updated_at: Mapped[datetime] = mapped_column(
        PRECISE_DATETIME,
        nullable=False,
        server_default=text("(clock_timestamp() AT TIME ZONE 'UTC')"),
        onupdate=text("(clock_timestamp() AT TIME ZONE 'UTC')"),
        sort_order=101,
    )


@event.listens_for(DataIssueRevision, "before_update")
@event.listens_for(DataIssueRevision, "before_delete")
def protect_revision(
    _mapper: object, _connection: object, _target: DataIssueRevision
) -> None:
    # Historical snapshots must remain stable for later comparisons.
    raise ValueError("Data Issue revisions are append-only")


@event.listens_for(DataIssueEvent, "before_update")
@event.listens_for(DataIssueEvent, "before_delete")
def protect_event(
    _mapper: object, _connection: object, _target: DataIssueEvent
) -> None:
    # Timeline rows retain the decision record even after an issue is purged.
    raise ValueError("Data Issue events are append-only")
