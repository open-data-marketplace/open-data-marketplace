"""Application identities reuse credentials with explicit publication and scanning boundaries."""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.audit.service import set_audit_actor
from app.authorization.principal import ApplicationPrincipal
from app.domains.model import Domain
from app.external_agents import service as credentials
from app.external_agents.model import ExternalAgentToken, ExternalApplication
from app.external_applications.schemas import (
    ExternalApplicationConfiguration,
    ExternalApplicationTokenCreate,
    ScanPermission,
)
from app.users.model import User

# Existing publication permissions are server-owned; these are never advertised as MCP grants for an application.
PUBLICATION_PERMISSIONS = frozenset(
    {
        "data_product_publish",
        "data_product_validate_publication",
        "data_product_publish.nominate_owner",
        "data_product_create_publication_draft",
        "data_product_get",
        "data_product_get_release",
        "data_product_list_releases",
    }
)


def current_application(
    db: Session,
    application_id: int,
    credential_id: int | None,
    domain_id: int,
    permissions: frozenset[str] | set[str],
    *,
    lock: bool = False,
) -> ApplicationPrincipal:
    # Current locking reads close the gap between authentication and an authorized committed write.
    if credential_id is None or credential_id <= 0:
        raise HTTPException(401, "Invalid or inactive application token")
    # FOR NO KEY UPDATE blocks grant changes while allowing rotation to reference the application.
    application = db.get(
        ExternalApplication,
        application_id,
        populate_existing=True,
        with_for_update={"key_share": True} if lock else False,
    )
    credential = db.get(
        ExternalAgentToken,
        credential_id,
        populate_existing=True,
        with_for_update={"of": ExternalAgentToken} if lock else False,
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    if (
        application is None
        or application.deleted_at is not None
        or not application.enabled
        or application.domain_id != domain_id
        or credential is None
        or credential.agent_id != application_id
        or credential.revoked_at is not None
        or (credential.expires_at is not None and credential.expires_at <= now)
        or db.get(Domain, domain_id) is None
    ):
        raise HTTPException(401, "Invalid or inactive application token")
    if not permissions.issubset(application.permissions):
        raise HTTPException(
            403,
            {
                "code": "APPLICATION_PERMISSION_REQUIRED",
                "message": "Application permission is required",
            },
        )
    return ApplicationPrincipal(
        application.id,
        credential.id,
        application.name,
        domain_id,
        frozenset(application.permissions),
    )


def get_application(
    db: Session, actor: User, application_id: int, *, lock: bool = False
) -> ExternalApplication:
    # Typed lookup prevents an agent ID or deleted application from crossing registry boundaries.
    credentials.require_admin(actor)
    application = db.get(
        ExternalApplication,
        application_id,
        with_for_update=lock,
        populate_existing=lock,
    )
    if application is None or application.deleted_at is not None:
        raise HTTPException(404, "External application not found")
    return application


def list_applications(db: Session, actor: User) -> list[ExternalApplication]:
    # Registration metadata and token prefixes remain administrator-only.
    credentials.require_admin(actor)
    return list(
        db.scalars(
            select(ExternalApplication)
            .where(ExternalApplication.deleted_at.is_(None))
            .options(selectinload(ExternalApplication.tokens))
            .order_by(ExternalApplication.id.desc())
        )
    )


def validate_domain(db: Session, data: ExternalApplicationConfiguration) -> None:
    # Accountable domains are resolved from the database, using the existing administrator assignment policy.
    if db.get(Domain, data.domain_id) is None:
        raise HTTPException(422, "Select an existing Data Domain")


def create_application(
    db: Session, actor: User, data: ExternalApplicationConfiguration
) -> ExternalApplication:
    # Registration establishes a stable application; generating credentials is a separate explicit action.
    credentials.require_admin(actor)
    validate_domain(db, data)
    set_audit_actor(db, actor)
    application = ExternalApplication(
        **data.model_dump(exclude={"scan_permissions", "api_permissions"}),
        domain_role="reader",
        permissions=sorted(set(data.api_permissions or data.scan_permissions)),
        created_by_id=actor.id,
    )
    db.add(application)
    db.commit()
    db.refresh(application)
    return application


def update_application(
    db: Session,
    actor: User,
    application_id: int,
    data: ExternalApplicationConfiguration,
) -> ExternalApplication:
    # Every issued credential observes the current assigned domain and enabled state on the next request.
    application = get_application(db, actor, application_id, lock=True)
    validate_domain(db, data)
    set_audit_actor(db, actor)
    for key, value in data.model_dump(
        exclude={"scan_permissions", "api_permissions"}
    ).items():
        setattr(application, key, value)
    # Older clients must not revoke grants merely by saving the existing registration fields.
    if data.api_permissions is not None:
        # Manual Source grants have their own administrator workflow and are not represented by this selection.
        source_grants = {
            permission
            for permission in application.permissions
            if permission.startswith("manual_asset_maintenance:")
        }
        application.permissions = sorted(source_grants | set(data.api_permissions))
    elif "scan_permissions" in data.model_fields_set:
        application.permissions = sorted(
            (set(application.permissions) - SCAN_PERMISSIONS)
            | set(data.scan_permissions)
        )
    for token in application.tokens:
        token.name, token.description = application.name, application.description
    db.commit()
    db.refresh(application)
    return application


def delete_application(db: Session, actor: User, application_id: int) -> None:
    # Retain publication attribution while immediately stopping every credential and hiding the deleted registration.
    application = get_application(db, actor, application_id, lock=True)
    set_audit_actor(db, actor)
    now = datetime.now(UTC).replace(tzinfo=None)
    application.enabled = False
    application.deleted_at = now
    for token in application.tokens:
        if token.revoked_at is None:
            token.revoked_at = now
    db.commit()


def issue_token(
    db: Session, actor: User, application_id: int, data: ExternalApplicationTokenCreate
) -> tuple[ExternalAgentToken, str]:
    # The same high-entropy digest mechanism serves both identity types; secrets are never stored.
    application = get_application(db, actor, application_id, lock=True)
    if not application.enabled or application.domain_id is None:
        raise HTTPException(
            409,
            "Enable the application and assign a current Data Domain before generating a token",
        )
    set_audit_actor(db, actor)
    record, secret = credentials.issue_credential(
        db, actor, application, data.expires_at
    )
    db.commit()
    db.refresh(record)
    return record, secret


def owned_token(
    db: Session, actor: User, application_id: int, token_id: int
) -> ExternalAgentToken:
    # Both the application and credential IDs must match before any lifecycle operation can run.
    application = get_application(db, actor, application_id)
    record = credentials.require_credential_kind(
        db.get(ExternalAgentToken, token_id), "external_application"
    )
    if record.agent_id != application.id:
        raise HTTPException(404, "Application credential not found")
    return record


def authenticate_application(db: Session, authorization: str) -> ApplicationPrincipal:
    # Identity validity is independent of the explicitly authorized application operation.
    record = credentials.authenticate_credential(db, authorization)
    application = record.application
    if (
        application is None
        or application.deleted_at is not None
        or not application.enabled
        or application.domain_id is None
        or db.get(Domain, application.domain_id) is None
    ):
        raise HTTPException(401, "Invalid or inactive application token")
    principal = ApplicationPrincipal(
        application.id,
        record.id,
        application.name,
        application.domain_id,
        frozenset(application.permissions),
    )
    set_audit_actor(db, principal)
    return principal


SCAN_PERMISSIONS: frozenset[ScanPermission] = frozenset(
    {
        "catalog_scan_scope_read",
        "catalog_scan_submit",
        "catalog_scan_job_read",
        "data_quality_mapping_read",
        "data_quality_scan_submit",
        "data_quality_scan_job_read",
        "data_quality_check_read",
        "data_quality_check_create",
        "data_quality_result_read",
        "data_quality_result_publish",
    }
)


def authenticate_token(db: Session, authorization: str) -> ApplicationPrincipal:
    # Authentication establishes identity; each operation checks its own grants.
    return authenticate_application(db, authorization)
