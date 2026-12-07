"""Read-only verification of canonical Business Term–Asset governance domains."""

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split

from app.assets.model import Asset
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import SessionLocal
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem


def audit(db: Session) -> dict[str, int]:
    """Count every persisted assertion, including domainless sources, without changing evidence."""
    rows = db.execute(
        select(Glossary.domain_id, SourceSystem.data_domain_id, func.count())
        .select_from(BusinessTermAssetMapping)
        .join(
            BusinessTerm, BusinessTerm.id == BusinessTermAssetMapping.business_term_id
        )
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .join(Asset, Asset.id == BusinessTermAssetMapping.asset_id)
        .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
        .group_by(Glossary.domain_id, SourceSystem.data_domain_id)
    )
    result = {"total": 0, "matching": 0, "cross_domain": 0, "unassigned": 0}
    for term_domain, asset_domain, count in rows:
        result["total"] += count
        category = (
            "unassigned"
            if asset_domain is None
            else "matching"
            if term_domain == asset_domain
            else "cross_domain"
        )
        result[category] += count
    return result


def main() -> None:
    """Fail verification on invalid mappings; corrections remain deliberate catalogue operations."""
    with SessionLocal() as db:
        db.connection().exec_driver_sql("START TRANSACTION READ ONLY")
        result = audit(db)
        db.rollback()
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(1 if result["cross_domain"] or result["unassigned"] else 0)


if __name__ == "__main__":
    main()
