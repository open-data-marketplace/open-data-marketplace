"""Publish the offline enterprise catalog's normal administrator policy."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.audit.context import AuditContext, bind_audit_context
from app.domains.model import Domain
from app.source_systems import scan_service
from app.source_systems.model import SourceSystem
from app.source_systems.scan_model import ScanPolicy
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput, ScopeRuleInput
from app.users.model import User
from scripts.reference_unity_domain_catalogs import (
    BANKING_CATALOGS,
    BANKING_QUARANTINE,
    DOMAIN_PREFIXES,
    SOURCE_CODE,
    SOURCE_NAME,
    rule_key,
)
from scripts.seed_bootstrap import ADMIN_USERNAME
from scripts.seed_reference_data import DOMAINS


def ensure_source_policy(db: Session) -> int:
    """Create one credential-free platform and publish its eighteen catalog assignments."""
    from scripts.seed_application_domains_and_daps import DEMO_MARKER

    created = 0
    with db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        source = db.scalar(select(SourceSystem).where(SourceSystem.code == SOURCE_CODE))
        team = db.scalars(
            select(ApplicationDomain).where(
                ApplicationDomain.name == "Technology and IT Services"
            )
        ).one()
        if source is None:
            source = SourceSystem(
                code=SOURCE_CODE,
                name=SOURCE_NAME,
                source_type="databricks_unity_catalog",
                description=f"{DEMO_MARKER} Offline enterprise catalog inventory; no live connection required.",
                environment="demo",
                application_domain_id=team.id,
                application_owner_id=team.application_domain_owner_id,
                is_active=True,
            )
            db.add(source)
            db.flush()
            created = 1
        elif source.source_type != "databricks_unity_catalog" or DEMO_MARKER not in (
            source.description or ""
        ):
            raise RuntimeError(
                "The enterprise demo source identity belongs to another fixture"
            )
        admin = db.scalars(select(User).where(User.username == ADMIN_USERNAME)).one()
        domains = {d.name: d for d in db.scalars(select(Domain))}
        scopes, assignments = [], []
        for definition in DOMAINS:
            patterns = (
                BANKING_CATALOGS
                if definition.key == "bank"
                else (f"{DOMAIN_PREFIXES[definition.key]}_*",)
            )
            for pattern in patterns:
                common = dict(
                    name=f"{definition.name} catalogs",
                    kind="catalog",
                    match="exact" if definition.key == "bank" else "glob",
                    pattern=pattern,
                    logical_key=rule_key(definition.key),
                )
                scopes.append(
                    ScopeRuleInput.model_validate({**common, "action": "include"})
                )
                assignments.append(
                    DomainRuleInput.model_validate(
                        {
                            **common,
                            "action": "domain",
                            "domain_id": domains[definition.name].id,
                        }
                    )
                )
        # A reviewed exclusion has its own stable identity and cannot carry a Domain assignment.
        scopes.append(
            ScopeRuleInput(
                name="Mandatory platform quarantine",
                kind="catalog",
                match="exact",
                pattern=BANKING_QUARANTINE,
                action="exclude",
                logical_key=rule_key("bank-quarantine"),
            )
        )
        settings = PolicyInput(
            catalog_review_enabled=True,
            default_scan_action="exclude",
            scope_rules=scopes,
            domain_rules=assignments,
        )
        current = (
            db.get(ScanPolicy, source.active_scan_policy_id)
            if source.active_scan_policy_id
            else None
        )
        unchanged = (
            current is not None
            and scan_service.policy_settings(db, current, compose=False).settings
            == settings
        )
    if not unchanged:
        draft = scan_service.save_draft(db, admin, source.id, settings)
        record = scan_service.get_policy(db, source.id, draft.id)
        preview = scan_service.preview(db, source, record)
        scan_service.publish(
            db, admin, source.id, draft.id, preview.token, launch_scan=False
        )
    # Service reads can autobegin even when the unchanged policy needs no write.
    db.commit()
    return created
