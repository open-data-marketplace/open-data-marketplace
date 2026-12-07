"""Administrator configuration for exact-domain contribution availability, with durable change history."""

from collections.abc import Callable
from hashlib import sha256

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator
from sqlalchemy import Boolean, CheckConstraint, ForeignKey, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.audit.changes import FieldChange
from app.audit.events import AuditEvent, AuditSubject
from app.audit.service import set_audit_actor
from app.audit.writer import write_audit_event
from app.authorization.policy import require_admin
from app.core.database.base import Base
from app.domains.model import Domain
from app.users.model import User


class FeatureScopeColumns:
    # Application and Data Domain settings use the same five experience switches.
    catalogue_foundation_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    quality_remediation_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    business_logical_modelling_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    delivery_consumption_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    glossary_business_terms_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )


class ApplicationFeatureScope(FeatureScopeColumns, Base):
    # A permanent singleton gives readers and settings writers one concurrency boundary.
    __tablename__ = "application_feature_scope"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_application_feature_scope_singleton"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)


class DomainFeatureScope(FeatureScopeColumns, Base):
    # Only customized domains need a row; absence preserves the full Marketplace experience.
    __tablename__ = "domain_feature_scope"

    domain_id: Mapped[int] = mapped_column(
        ForeignKey("domain.id", ondelete="CASCADE"), primary_key=True
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class FeatureScopeValues(BaseModel):
    # Closed, strict Boolean inputs prevent misspelled groups or coercion from changing settings.
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    catalogue_foundation_enabled: StrictBool = True
    quality_remediation_enabled: StrictBool = True
    business_logical_modelling_enabled: StrictBool = True
    delivery_consumption_enabled: StrictBool = True
    glossary_business_terms_enabled: StrictBool = True


class DomainFeatureScopeRead(BaseModel):
    # Every domain is returned with effective settings, including domains with no stored override.
    domain_id: int
    name: str
    parent_domain_id: int | None
    settings: FeatureScopeValues
    customized: bool
    version: str


class DomainFeatureScopeChange(BaseModel):
    # The previous effective-state token also protects the first edit and resets of absent rows.
    model_config = ConfigDict(extra="forbid")

    domain_id: int = Field(gt=0)
    version: str = Field(pattern=r"^[a-f0-9]{64}$")
    settings: FeatureScopeValues


class DomainFeatureScopeUpdate(BaseModel):
    # One save changes a reviewed set of distinct domains atomically.
    model_config = ConfigDict(extra="forbid")

    changes: list[DomainFeatureScopeChange] = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def distinct_domains(self) -> "DomainFeatureScopeUpdate":
        # Duplicate rows would otherwise give one domain contradictory instructions in a save.
        if len({change.domain_id for change in self.changes}) != len(self.changes):
            raise ValueError("Each Data Domain may appear only once")
        return self


class ApplicationFeatureScopeRead(BaseModel):
    # A version protects application settings from concurrent edits.
    settings: FeatureScopeValues
    version: str


class ExperienceScopesRead(BaseModel):
    # Settings edits both levels in the same draft.
    application: ApplicationFeatureScopeRead
    domains: list[DomainFeatureScopeRead]


class ExperienceScopesUpdate(DomainFeatureScopeUpdate):
    # An administrator can save the application row, domains, or both together.
    changes: list[DomainFeatureScopeChange] = Field(
        default_factory=list, max_length=1000
    )
    application: ApplicationFeatureScopeRead | None = None

    @model_validator(mode="after")
    def has_changes(self) -> "ExperienceScopesUpdate":
        if self.application is None and not self.changes:
            raise ValueError("Choose at least one experience setting to save")
        return self


def application_scope(
    db: Session, *, lock: bool = False, exclusive: bool = False
) -> ApplicationFeatureScope | None:
    # Shared writer locks fence global activation changes across in-flight contributions.
    statement = select(ApplicationFeatureScope).execution_options(
        populate_existing=True
    )
    if lock or exclusive:
        statement = statement.with_for_update(read=not exclusive)
    return db.scalar(statement)


def read_experience_scopes(db: Session, actor: User) -> ExperienceScopesRead:
    # Only administrators can see saved per-domain settings or their concurrency tokens.
    require_admin(actor)
    values = effective_settings(application_scope(db))
    return ExperienceScopesRead(
        application=ApplicationFeatureScopeRead(
            settings=values, version=scope_version(0, values)
        ),
        domains=read_feature_scopes(db, actor),
    )


def update_experience_scopes(
    db: Session, actor: User, data: ExperienceScopesUpdate
) -> ExperienceScopesRead:
    # Apply both levels in one transaction so a stale row cannot leave a partial save.
    def apply_application() -> None:
        if data.application is None:
            return
        scope = application_scope(db, exclusive=True)
        before = effective_settings(scope)
        if scope is None or data.application.version != scope_version(0, before):
            raise HTTPException(
                409, "Application experience settings changed. Reload before saving."
            )
        after = data.application.settings
        if before == after:
            return
        for field, value in after.model_dump().items():
            setattr(scope, field, value)
        write_audit_event(
            db,
            AuditEvent(
                category="operational",
                operation="update",
                subjects=(AuditSubject("user", str(actor.id), "primary"),),
                description="Application-wide experience settings updated",
                object_type="application_feature_scope",
                object_id="1",
                change_model="application_feature_scope",
                field_changes={
                    field: FieldChange(getattr(before, field), value)
                    for field, value in after.model_dump().items()
                },
            ),
            actor=actor,
        )

    update_feature_scopes(db, actor, data, apply_application=apply_application)
    return read_experience_scopes(db, actor)


def effective_settings(
    scope: DomainFeatureScope | ApplicationFeatureScope | None,
) -> FeatureScopeValues:
    # Parent settings never flow into children; no row always means every group is enabled.
    return FeatureScopeValues.model_validate(scope) if scope else FeatureScopeValues()


def scope_version(domain_id: int, values: FeatureScopeValues) -> str:
    # Bind the optimistic token to both the domain and its complete effective configuration.
    return sha256(f"{domain_id}:{values.model_dump_json()}".encode()).hexdigest()


def read_feature_scopes(db: Session, actor: User) -> list[DomainFeatureScopeRead]:
    # This settings inventory is administrator-only and deliberately independent of catalogue visibility.
    require_admin(actor)
    rows = db.execute(
        select(Domain, DomainFeatureScope)
        .outerjoin(DomainFeatureScope, DomainFeatureScope.domain_id == Domain.id)
        .order_by(Domain.name, Domain.id)
    )
    result = []
    for domain, scope in rows:
        settings = effective_settings(scope)
        result.append(
            DomainFeatureScopeRead(
                domain_id=domain.id,
                name=domain.name,
                parent_domain_id=domain.parent_domain_id,
                settings=settings,
                customized=not all(settings.model_dump().values()),
                version=scope_version(domain.id, settings),
            )
        )
    return result


def update_feature_scopes(
    db: Session,
    actor: User,
    data: DomainFeatureScopeUpdate,
    *,
    apply_application: Callable[[], None] | None = None,
) -> list[DomainFeatureScopeRead]:
    require_admin(actor)
    set_audit_actor(db, actor)
    # Lock permanent parent rows in ID order, including domains whose configuration does not yet exist.
    identifiers = sorted(change.domain_id for change in data.changes)
    try:
        if apply_application is not None:
            apply_application()
        domains = list(
            db.scalars(
                select(Domain)
                .where(Domain.id.in_(identifiers))
                .order_by(Domain.id)
                .with_for_update()
            )
        )
        if len(domains) != len(identifiers):
            raise HTTPException(404, "A selected Data Domain no longer exists")
        scopes = {
            scope.domain_id: scope
            for scope in db.scalars(
                select(DomainFeatureScope).where(
                    DomainFeatureScope.domain_id.in_(identifiers)
                )
            )
        }
        # Validate the whole save before changing any rows or recording success events.
        for change in data.changes:
            if change.version != scope_version(
                change.domain_id, effective_settings(scopes.get(change.domain_id))
            ):
                raise HTTPException(
                    409,
                    "Feature scope changed in another session. Reload settings before saving.",
                )
        for change in data.changes:
            scope = scopes.get(change.domain_id)
            before = effective_settings(scope)
            after = change.settings
            if before == after:
                continue
            reset = all(after.model_dump().values())
            if reset:
                if scope is not None:
                    db.delete(scope)
            else:
                if scope is None:
                    scope = DomainFeatureScope(domain_id=change.domain_id)
                    db.add(scope)
                for field, value in after.model_dump().items():
                    setattr(scope, field, value)
                scope.updated_by_user_id = actor.id
            # Logical before/after values survive deleting an override, so a reset records true rather than NULL.
            write_audit_event(
                db,
                AuditEvent(
                    category="operational",
                    operation="update",
                    subjects=(
                        AuditSubject("data_domain", str(change.domain_id), "primary"),
                    ),
                    description="Domain feature scope restored to defaults"
                    if reset
                    else "Domain feature scope updated",
                    object_type="domain_feature_scope",
                    object_id=str(change.domain_id),
                    change_model="domain_feature_scope",
                    data_domain_id=change.domain_id,
                    field_changes={
                        field: FieldChange(getattr(before, field), value)
                        for field, value in after.model_dump().items()
                    },
                ),
                actor=actor,
            )
        db.commit()
    except Exception:
        # Audit failures and conflicts must roll back the entire matrix save, never leave a partial update.
        db.rollback()
        raise
    return read_feature_scopes(db, actor)
