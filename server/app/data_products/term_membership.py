"""Keep Product meaning within the Business Term's accountable Data Domain."""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.business_terms.models.term import BusinessTerm
from app.data_products.model import DataProduct
from app.glossaries.model import Glossary


def require_term_domain(db: Session, term: BusinessTerm, product_id: int) -> None:
    """Lock current governance before proposing, restoring or publishing a Product link."""
    glossary = db.get(
        Glossary, term.glossary_id, with_for_update=True, populate_existing=True
    )
    product = db.get(
        DataProduct, product_id, with_for_update=True, populate_existing=True
    )
    if glossary is None or product is None:
        raise HTTPException(404, "Data Product or Glossary not found")
    if product.domain_id != glossary.domain_id:
        raise HTTPException(
            422, "Data Products and Business Terms must belong to the same Data Domain"
        )
