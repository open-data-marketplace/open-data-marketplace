"""Read-only verification of Product–Business Term governance domains."""

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split

from app.business_terms.models.term import BusinessTerm
from app.core.database.session import SessionLocal
from app.data_products.model import DataProduct, DataProductBusinessTerm
from app.glossaries.model import Glossary


def audit(db: Session) -> dict[str, int]:
    """Include draft, published and retired links without rewriting relationship history."""
    rows = db.execute(
        select(DataProduct.domain_id, Glossary.domain_id, func.count())
        .select_from(DataProductBusinessTerm)
        .join(DataProduct, DataProduct.id == DataProductBusinessTerm.data_product_id)
        .join(BusinessTerm, BusinessTerm.id == DataProductBusinessTerm.business_term_id)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .group_by(DataProduct.domain_id, Glossary.domain_id)
    )
    result = {"total": 0, "matching": 0, "cross_domain": 0}
    for product_domain, term_domain, count in rows:
        result["total"] += count
        result["matching" if product_domain == term_domain else "cross_domain"] += count
    return result


def main() -> None:
    """Fail verification on any domain mismatch; leave corrections to explicit catalogue operations."""
    with SessionLocal() as db:
        db.connection().exec_driver_sql("START TRANSACTION READ ONLY")
        result = audit(db)
        db.rollback()
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(1 if result["cross_domain"] else 0)


if __name__ == "__main__":
    main()
