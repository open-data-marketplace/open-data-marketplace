"""Strict queued-work equivalence and durable logical-submission evidence."""

import hashlib
import json
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.connectors.models import DiscoveryScope
from app.domains.model import Domain
from app.source_systems.model import (
    SourceScanSubmission,
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.users.model import User


def digest(value: object) -> str:
    # Persist only opaque equivalence evidence, not credentials or authorization payloads.
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def normalize_scope(
    scope: dict[str, JsonValue] | None, *, job_kind: str = "sync"
) -> dict[str, JsonValue] | None:
    # Missing scope uses saved configuration; explicit empty selections and case remain significant.
    if scope is None:
        return None
    if job_kind == "quality":
        from app.external_applications.quality_schemas import ApplicationQualityScope

        # Quality authority and the selected Soda UUID must not be normalized as discovery filters.
        return ApplicationQualityScope.model_validate(scope).model_dump(mode="json")
    normalized = DiscoveryScope.model_validate(scope).model_dump(mode="json")
    for field in ("catalogs", "databases", "schemas"):
        names = normalized[field]
        if isinstance(names, list):
            normalized[field] = sorted(names)
    return normalized


def equivalence(
    db: Session,
    source: SourceSystem,
    run: SourceSystemSyncRun,
    authority: dict[str, JsonValue] | None,
) -> str | None:
    # Unknown internal callers retain independent work rather than borrowing an unproven authority boundary.
    if authority is None:
        return None
    connection = db.scalar(
        select(SourceSystemConnection)
        .where(SourceSystemConnection.source_system_id == source.id)
        .execution_options(populate_existing=True)
    )
    connection_state = (
        {
            column.name: getattr(connection, column.name)
            for column in SourceSystemConnection.__table__.columns
            if column.name not in {"encrypted_password", "created_at"}
        }
        if connection
        else None
    )
    user = (
        db.get(User, run.requested_by_id, populate_existing=True)
        if run.requested_by_id
        else None
    )
    domain = (
        db.get(Domain, source.data_domain_id, populate_existing=True)
        if source.data_domain_id
        else None
    )
    application_domain = (
        db.get(ApplicationDomain, source.application_domain_id, populate_existing=True)
        if source.application_domain_id
        else None
    )
    # Source.updated_at is also touched by operational acceptance; compare actual configuration instead.
    # Immutable policy IDs, delegated revisions, source settings and credential versions all qualify reuse.
    return digest(
        {
            "version": 1,
            "source": {
                column.name: getattr(source, column.name)
                for column in SourceSystem.__table__.columns
                if column.name
                not in {"execution_generation", "created_at", "updated_at"}
            },
            "connection": connection_state,
            "domain_revision": domain.updated_at if domain else None,
            "application_domain_revision": application_domain.updated_at
            if application_domain
            else None,
            "scope": normalize_scope(run.scope_json, job_kind=run.job_kind),
            "kind": run.job_kind,
            "authority": authority,
            "requester": [user.id, user.role, user.is_disabled, user.updated_at]
            if user
            else None,
            "policy": run.scan_policy_id,
            "mapping": run.mapping_snapshot,
            "lineage": run.lineage_snapshot,
            "performance": run.performance_settings,
        }
    )


def submission_feedback(
    run: SourceSystemSyncRun,
    submission: SourceScanSubmission,
    outcome: Literal["created", "coalesced", "replayed"],
) -> None:
    # The execution ID stays stable; each caller receives an explicit explanation of its own acceptance.
    run.submission_id = submission.id
    run.submission_outcome = outcome
    run.submission_message = (
        f"An equivalent scan is already queued — request #{run.id}."
        if outcome == "coalesced"
        else f"This submission was already accepted — request #{run.id}."
        if outcome == "replayed"
        else f"Scan queued — request #{run.id}."
    )
