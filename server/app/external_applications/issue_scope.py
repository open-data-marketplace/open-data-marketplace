"""SQL visibility shared by application Issue discovery and linked context."""

from fastapi import HTTPException
from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.assets.model import Asset
from app.authorization.principal import ApplicationPrincipal
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.data_issues.model import DataIssue, DataIssueEvidence, DataIssueSubject
from app.data_products.model import DataProduct
from app.data_quality.model import DataQualityCheck, DataQualityResult
from app.data_use_contracts.models import DataUseContract
from app.domains.model import Domain
from app.external_agents.issue_principal import IssueAgentPrincipal
from app.external_agents.service import current_agent
from app.external_applications.catalog_schemas import ApplicationTermFilters
from app.external_applications.catalog_service import term_query
from app.external_applications.service import current_application
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase

# These identities share Issue API policy without converting an agent into an application or human.
IssueApiActor = ApplicationPrincipal | IssueAgentPrincipal
API_ISSUE_ACTORS = (ApplicationPrincipal, IssueAgentPrincipal)


def authorize(
    db: Session, actor: IssueApiActor, permission: str, *, lock: bool = False
) -> None:
    # Live registration and credential checks prevent revoked grants surviving an authenticated request.
    if isinstance(actor, IssueAgentPrincipal):
        # New API-policy grants never reinterpret the old create/comment allow-list.
        mapped = {
            "issue_read": "data_issue_get_workspace",
            "issue_create": "data_issue_report",
            "issue_evidence_write": "data_issue_add_evidence",
            "issue_workflow_write": "data_issue_update_progress",
        }[permission]
        current_agent(db, actor, {"data_issue_get_workspace", mapped}, lock=lock)
        return
    current_application(
        db,
        actor.application_id,
        actor.credential_id,
        actor.domain_id,
        {"issue_read", permission},
        lock=lock,
    )


def subject_queries(actor: IssueApiActor) -> dict[str, Select]:
    # Compact linked context follows the same public and exact-domain catalogue boundaries as discovery.
    assets = select(Asset.id).where(
        Asset.effective_domain_id == actor.domain_id, Asset.scan_eligible.is_(True)
    )
    sources = select(SourceSystem.id).where(
        or_(
            SourceSystem.data_domain_id == actor.domain_id,
            SourceSystem.id.in_(
                select(Asset.source_system_id).where(Asset.id.in_(assets))
            ),
        )
    )
    terms = term_query(actor, ApplicationTermFilters()).with_only_columns(
        BusinessTerm.id
    )
    return {
        "asset": assets,
        "data_product": select(DataProduct.id).where(
            DataProduct.domain_id == actor.domain_id, DataProduct.status == "published"
        ),
        "glossary": select(Glossary.id).where(
            Glossary.domain_id == actor.domain_id,
            Glossary.status == "public",
            Glossary.is_collection.is_(False),
        ),
        "business_term": terms,
        "data_domain": select(Domain.id).where(Domain.id == actor.domain_id),
        "source_system": sources,
        "application_domain": select(ApplicationDomain.id).where(
            ApplicationDomain.id.in_(
                select(SourceSystem.application_domain_id).where(
                    SourceSystem.id.in_(sources)
                )
            )
        ),
        "use_case": select(UseCase.id).where(UseCase.domain_id == actor.domain_id),
        "data_use_contract": select(DataUseContract.id).where(
            DataUseContract.use_case_id.in_(
                select(UseCase.id).where(UseCase.domain_id == actor.domain_id)
            )
        ),
    }


def visible_issues(actor: IssueApiActor):
    # A hidden subject excludes the entire Issue before totals and paging, including affected context.
    invalid = or_(
        *(
            and_(
                getattr(DataIssueSubject, f"{kind}_id").is_not(None),
                getattr(DataIssueSubject, f"{kind}_id").not_in(query),
            )
            for kind, query in subject_queries(actor).items()
        )
    )
    return and_(
        DataIssue.data_domain_id == actor.domain_id,
        ~select(DataIssueSubject.id)
        .where(DataIssueSubject.issue_id == DataIssue.id, invalid)
        .exists(),
    )


def resolve_subject(
    db: Session, actor: IssueApiActor, model: type, kind: str, identity: int
) -> object:
    # SQL checks apply even when a foreign object is already cached in this Session.
    row = db.scalar(
        select(model)
        .where(model.id == identity, model.id.in_(subject_queries(actor)[kind]))
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise HTTPException(404, "Subject not found")
    return row


def result_ids(actor: IssueApiActor) -> Select:
    # Quality evidence inherits its checked Asset's effective Data Domain and retained visibility.
    return (
        select(DataQualityResult.id)
        .join(DataQualityCheck, DataQualityCheck.id == DataQualityResult.check_id)
        .where(DataQualityCheck.asset_id.in_(subject_queries(actor)["asset"]))
    )


def revision_ids(actor: IssueApiActor) -> Select:
    # Historical published revisions are durable evidence; working revisions remain private.
    return select(BusinessTermRevision.id).where(
        BusinessTermRevision.business_term_id.in_(
            subject_queries(actor)["business_term"]
        ),
        BusinessTermRevision.published_at.is_not(None),
    )


def visible_evidence(actor: IssueApiActor):
    # Evidence pointers cannot disclose private revisions or results from a foreign Asset.
    return and_(
        or_(
            DataIssueEvidence.business_term_revision_id.is_(None),
            DataIssueEvidence.business_term_revision_id.in_(revision_ids(actor)),
        ),
        or_(
            DataIssueEvidence.result_id.is_(None),
            DataIssueEvidence.result_id.in_(result_ids(actor)),
        ),
    )
