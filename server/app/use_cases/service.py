from collections.abc import Sequence
from typing import Literal

from fastapi import (
    HTTPException,
)
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
    require_resource_contribution,
)
from app.authorization.principal import AgentPrincipal, Principal
from app.business_terms.models.term import BusinessTerm
from app.core.database.expressions import catalogue_text
from app.domains.model import Domain
from app.domains.schemas import DomainResponse
from app.external_agents.permissions import require_tool
from app.glossaries.model import Glossary
from app.glossaries.repository import restrict_to_visible
from app.semantic_index.indexing import catalogue
from app.semantic_index.model import SemanticEntityType as SemanticEntity
from app.tags.entity_types import TagEntityType
from app.tags.filtering import TagFilter, tag_predicate
from app.use_cases.model import UseCase, UseCaseBusinessTerm
from app.use_cases.schemas import (
    UseCaseBusinessTermResponse,
    UseCaseDetailResponse,
    UseCasePageResponse,
    UseCasePatch,
    UseCaseResponse,
    UseCaseWrite,
)
from app.use_cases.strategic_definitions import STRATEGIC_FIELDS
from app.use_cases.strategy import apply_strategy, strategy_filters, strategy_search
from app.users.model import User
from app.users.schemas import UserIdentity


def list_use_cases(
    db: Session,
    current_user: User,
    search: str = "",
    sort: Literal["recent", "name-asc", "name-desc"] = "recent",
    offset: int = 0,
    limit: int = 12,
    *,
    domain_ids: list[int] | None = None,
    statuses: list[Literal["proposed", "active", "retired"]] | None = None,
    types: list[Literal["offensive", "defensive"]] | None = None,
    tag_filter: TagFilter | None = None,
    strategic_importances: Sequence[str] | None = None,
    strategic_drivers: Sequence[str] | None = None,
) -> UseCasePageResponse:
    conditions = strategy_filters(strategic_importances, strategic_drivers)
    # Use the same Tag predicate for page rows and the total count.
    if tag_filter and tag_filter.ids:
        conditions.append(
            tag_predicate(TagEntityType.USE_CASE, UseCase.id.expression, tag_filter)
        )
    if domain_ids:
        conditions.append(UseCase.domain_id.in_(domain_ids))
    if statuses:
        conditions.append(UseCase.status.in_(statuses))
    if types:
        conditions.append(UseCase.type.in_(types))
    search_term = search.strip()
    if search_term:
        conditions.append(
            or_(
                strategy_search(search_term),
                UseCase.name.contains(search_term, autoescape=True),
                UseCase.description.contains(search_term, autoescape=True),
                UseCase.business_objective.contains(search_term, autoescape=True),
                Domain.name.contains(search_term, autoescape=True),
                User.username.contains(search_term, autoescape=True),
                catalogue_text(
                    func.concat(User.firstname, " ", User.lastname)
                ).contains(search_term, autoescape=True),
            )
        )
    statement = (
        select(UseCase)
        .join(Domain, UseCase.domain_id == Domain.id)
        .join(User, UseCase.use_case_owner_id == User.id)
        .where(*conditions)
    )
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    if sort == "name-asc":
        statement = statement.order_by(UseCase.name.asc(), UseCase.id.asc())
    elif sort == "name-desc":
        statement = statement.order_by(UseCase.name.desc(), UseCase.id.desc())
    else:
        statement = statement.order_by(UseCase.updated_at.desc(), UseCase.id.desc())
    items = list(db.scalars(statement.offset(offset).limit(limit)).all())
    return UseCasePageResponse(
        items=[UseCaseResponse.model_validate(item) for item in items], total=total
    )


def read_use_case(use_case_id: int, db: Session, current_user: Principal) -> UseCase:
    use_case = db.get(UseCase, use_case_id)
    if use_case is None:
        raise HTTPException(status_code=404, detail="Use case not found")
    return use_case


def use_case_detail(
    use_case: UseCase, db: Session, current_user: Principal
) -> UseCaseDetailResponse:
    statement = restrict_to_visible(
        select(BusinessTerm)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .join(
            UseCaseBusinessTerm,
            UseCaseBusinessTerm.business_term_id == BusinessTerm.id,
        )
        .where(
            UseCaseBusinessTerm.use_case_id == use_case.id,
            BusinessTerm.archived.is_(False),
        ),
        current_user,
    ).order_by(BusinessTerm.name, BusinessTerm.id)
    return UseCaseDetailResponse(
        **UseCaseResponse.model_validate(use_case).model_dump(),
        business_terms=[
            UseCaseBusinessTermResponse.model_validate(term)
            for term in db.scalars(statement)
        ],
        owner=UserIdentity.model_validate(db.get(User, use_case.use_case_owner_id)),
        domain=DomainResponse.model_validate(db.get(Domain, use_case.domain_id)),
    )


def link_business_terms(
    db: Session,
    use_case: UseCase,
    term_ids: list[int],
    actor: Principal,
    *,
    replace: bool = False,
) -> int:
    """Validate visible endpoints, then add missing links without committing."""
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    require_resource_contribution(db, actor, use_case, CA.RELATIONSHIPS)
    statement = restrict_to_visible(
        select(BusinessTerm)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .where(BusinessTerm.id.in_(term_ids), BusinessTerm.archived.is_(False)),
        actor,
    )
    terms = list(db.scalars(statement))
    if {term.id for term in terms} != set(term_ids):
        raise HTTPException(
            status_code=422,
            detail="Business terms must be existing, readable and non-archived",
        )
    existing = {
        link.business_term_id
        for link in db.scalars(
            select(UseCaseBusinessTerm).where(
                UseCaseBusinessTerm.use_case_id == use_case.id
            )
        )
    }
    if replace:
        db.execute(
            delete(UseCaseBusinessTerm).where(
                UseCaseBusinessTerm.use_case_id == use_case.id,
                UseCaseBusinessTerm.business_term_id.not_in(term_ids),
            )
        )
    missing = set(term_ids) - existing
    db.add_all(
        UseCaseBusinessTerm(use_case_id=use_case.id, business_term_id=identifier)
        for identifier in sorted(missing)
    )
    db.flush()
    # Removed terms also need rebuilding after their association is gone.
    changed = missing | (existing - set(term_ids) if replace else set())
    if changed:
        catalogue.entities_changed(
            db,
            [
                (SemanticEntity.USE_CASE, use_case.id),
                *[
                    (SemanticEntity.BUSINESS_TERM, identifier)
                    for identifier in sorted(changed)
                ],
            ],
        )
    return len(missing)


def require_use_case_editor(
    current_user: Principal, domain_id: int, db: Session
) -> None:
    if not policy.can_manage_use_case_domain(db, current_user, domain_id):
        raise HTTPException(status_code=403, detail="You cannot manage use cases")


def validate_use_case_references(data: UseCaseWrite, db: Session) -> None:
    if db.get(Domain, data.domain_id) is None:
        raise HTTPException(
            status_code=422, detail="Data domain must be an existing domain"
        )
    if db.get(User, data.use_case_owner_id) is None:
        raise HTTPException(
            status_code=422, detail="Use case owner must be an existing user"
        )


def commit_use_case(use_case: UseCase, db: Session) -> UseCase:
    try:
        if catalogue.worker_settings().indexing_enabled:
            db.flush()
            catalogue.entities_changed(db, [(SemanticEntity.USE_CASE, use_case.id)])
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Use case could not be saved"
        ) from None
    db.refresh(use_case)
    return use_case


def authorize_use_case_creation(
    data: UseCaseWrite, db: Session, current_user: Principal
) -> None:
    # Both a new creation and recovery of a previous result require current creation authority.
    if isinstance(current_user, AgentPrincipal):
        # Independent creators need their own grant and exact-domain stewardship, never issuer authority.
        require_tool(current_user, "use_case_create", None)
        if not policy.can_create_use_case(db, current_user, data.domain_id):
            raise HTTPException(status_code=403, detail="You cannot manage use cases")
    validate_use_case_references(data, db)
    if isinstance(current_user, User):
        if not policy.can_create_use_case(db, current_user, data.domain_id):
            raise HTTPException(status_code=403, detail="You cannot manage use cases")
    if (
        isinstance(current_user, User)
        and not policy.can_transfer_use_case_ownership(current_user)
        and data.use_case_owner_id != current_user.id
    ):
        raise HTTPException(
            status_code=403, detail="You can only assign yourself as Use Case owner"
        )


def create_use_case(
    data: UseCaseWrite, db: Session, current_user: Principal, *, commit: bool = True
) -> UseCase:
    # Coordinators may include retry evidence in this same transaction before taking ownership of commit.
    set_audit_actor(db, current_user)
    authorize_use_case_creation(data, db, current_user)
    require_contribution(
        db,
        current_user,
        authorized=True,
        action=CA.CREATE,
        scopes=[ContributionScope(CS.USE_CASE, data.domain_id)],
    )
    use_case = UseCase(
        **data.model_dump(exclude={"business_term_ids"} | STRATEGIC_FIELDS)
    )
    apply_strategy(db, use_case, data, current_user)
    db.add(use_case)
    if data.business_term_ids:
        db.flush()
        link_business_terms(db, use_case, data.business_term_ids, current_user)
    return commit_use_case(use_case, db) if commit else use_case


def update_use_case(
    use_case_id: int, data: UseCaseWrite | UseCasePatch, db: Session, current_user: User
) -> UseCase:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    use_case = db.get(
        UseCase, use_case_id, with_for_update={"of": UseCase}, populate_existing=True
    )
    if use_case is None:
        raise HTTPException(status_code=404, detail="Use case not found")
    # Merge core fields for PATCH without changing the assessment fields omitted by legacy PUT callers.
    original_data = data
    if isinstance(data, UseCasePatch):
        core = {
            field: getattr(use_case, field)
            for field in (
                "name",
                "description",
                "business_objective",
                "type",
                "use_case_owner_id",
                "domain_id",
                "status",
            )
        }
        data = UseCaseWrite.model_validate(
            core | data.model_dump(exclude=set(STRATEGIC_FIELDS), exclude_unset=True)
        )
    validate_use_case_references(data, db)
    require_use_case_editor(current_user, use_case.domain_id, db)
    if data.domain_id != use_case.domain_id:
        require_use_case_editor(current_user, data.domain_id, db)
    if (
        not policy.can_transfer_use_case_ownership(current_user)
        and data.use_case_owner_id != use_case.use_case_owner_id
    ):
        raise HTTPException(
            status_code=403, detail="Only admins can transfer Use Case ownership"
        )
    require_resource_contribution(
        db,
        current_user,
        use_case,
        destination=ContributionScope(CS.USE_CASE, data.domain_id),
    )
    apply_strategy(db, use_case, original_data, current_user)
    if "business_term_ids" in data.model_fields_set:
        link_business_terms(
            db,
            use_case,
            data.business_term_ids,
            current_user,
            replace=True,
        )
    for field, value in data.model_dump(
        exclude={"business_term_ids"} | STRATEGIC_FIELDS
    ).items():
        setattr(use_case, field, value)
    return commit_use_case(use_case, db)
