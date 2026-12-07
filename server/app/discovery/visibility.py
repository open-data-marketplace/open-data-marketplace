"""One disclosure policy for anonymous JSON, search, graph and Markdown readers."""

from functools import cached_property

from fastapi import HTTPException
from sqlalchemy import ColumnElement, false, or_, select, true
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.authorization.experience_access import guest_catalogue_available
from app.business_terms.models.term import BusinessTerm
from app.classifications.discovery import effective_relation
from app.classifications.model import Classification
from app.critical_data_elements.model import CriticalDataElement as CDE
from app.data_products.model import DataProduct
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_visibility_clause
from app.logical_data_models.model import LogicalDataModel
from app.tags.models import Tag
from app.use_cases.model import UseCase

MODELS = {
    "domain": Domain,
    "data_product": DataProduct,
    "glossary": Glossary,
    "business_term": BusinessTerm,
    "data_asset": Asset,
    "critical_data_element": CDE,
    "tag": Tag,
    "use_case": UseCase,
    "classification": Classification,
}


class PublicVisibility:
    """Apply each catalogue family's anonymous discovery rules consistently."""

    @cached_property
    def effective(self):
        # Reuse the existing recursive inheritance engine, including restrictions from hidden sources.
        return effective_relation()

    def classified_public(self, kind: str) -> ColumnElement[bool]:
        # Unclassified is not public; a restrictive inherited source overrides a direct PUBLIC label.
        model = MODELS[kind]
        return model.id.in_(
            select(self.effective.c.target_id).where(
                self.effective.c.target_type == kind.upper(), self.effective.c.rank == 1
            )
        )

    def clause(self, kind: str) -> ColumnElement[bool]:
        # Global availability applies before queries can disclose either identities or counts.
        return guest_catalogue_available(kind) & self.published_clause(kind)

    def published_clause(self, kind: str) -> ColumnElement[bool]:
        # Families without an explicit publication/disclosure mechanism stay private.
        if kind == "glossary":
            return Glossary.status == "public"
        if kind == "business_term":
            return (
                BusinessTerm.archived.is_(False)
                & BusinessTerm.effective_published_revision_id.is_not(None)
                & reference_visibility_clause(None)
                & BusinessTerm.glossary_id.in_(
                    select(Glossary.id).where(self.clause("glossary"))
                )
            )
        if kind == "data_product":
            # Published Data Products are public regardless of classification.
            return DataProduct.status == "published"
        if kind == "use_case":
            # Use Cases are shared business context; every lifecycle state is public.
            return true()
        if kind == "data_asset":
            # Asset metadata is discoverable in every state; source access remains separate.
            return true()
        if kind == "critical_data_element":
            return (CDE.status == "APPROVED") & CDE.business_term_id.in_(
                select(BusinessTerm.id).where(self.clause("business_term"))
            )
        if kind == "tag":
            # Tags are shared vocabulary: every active tag is public regardless of classification.
            return Tag.is_active.is_(True)
        if kind == "domain":
            # Domain names and descriptions accompany publicly discoverable catalogue content.
            return or_(
                Domain.id.in_(
                    select(Glossary.domain_id).where(self.clause("glossary"))
                ),
                Domain.id.in_(
                    select(DataProduct.domain_id).where(self.clause("data_product"))
                ),
                Domain.id.in_(
                    select(UseCase.domain_id).where(UseCase.domain_id.is_not(None))
                ),
                Domain.id.in_(
                    select(LogicalDataModel.data_domain_id).where(
                        LogicalDataModel.status == "published",
                        LogicalDataModel.data_domain_id.is_not(None),
                    )
                ),
            )
        if kind == "classification":
            return Classification.code.in_(
                ["PUBLIC", "INTERNAL", "CONFIDENTIAL", "HIGHLY_CONFIDENTIAL"]
            )
        return false()

    def ids(self, kind: str):
        # Related queries use the same SQL selection before counts, pagination or serialization.
        return select(MODELS[kind].id).where(self.clause(kind))

    def require(self, db: Session, kind: str, identity: int) -> None:
        # Hidden and nonexistent resources are indistinguishable to anonymous readers.
        if (
            kind not in MODELS
            or db.scalar(self.ids(kind).where(MODELS[kind].id == identity)) is None
        ):
            raise HTTPException(404, "Public metadata not found")
