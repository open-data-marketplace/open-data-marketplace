"""Reconcile International's country domains without changing demo seeds.

Dry run by default. Pass --database-name matching DB_NAME and --apply to persist.
"""

import argparse
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.context import AuditContext, bind_audit_context
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import SessionLocal, engine
from app.domains.model import Domain
from app.domains.repository import lock_domain_hierarchy
from app.domains.service import validate_parent_domain
from app.semantic_index.indexing import catalogue
from app.users.domain_responsibility import UserDomainResponsibility

COUNTRIES = (
    "Belgium",
    "Czechia",
    "Greece",
    "Hungary",
    "Poland",
    "Romania",
    "Slovakia",
    "Spain",
)


def reconcile(db: Session, *, apply: bool = False) -> dict[str, list[str]]:
    """Plan or apply one atomic hierarchy change; the caller owns the transaction."""
    hierarchy = lock_domain_hierarchy(db)
    by_name: dict[str, list[Domain]] = {}
    for domain in hierarchy.values():
        by_name.setdefault(domain.name.strip().casefold(), []).append(domain)

    # Names are not unique in the schema: refuse ambiguity rather than choose an ID.
    for name in ("International", *COUNTRIES):
        matches = by_name.get(name.casefold(), [])
        if len(matches) > 1 or (name == "International" and not matches):
            raise ValueError(
                f"Expected exactly one {name} domain; found {len(matches)}."
            )
    international = by_name["international"][0]
    country_keys = {name.casefold() for name in COUNTRIES}
    unexpected = [
        domain.name
        for domain in hierarchy.values()
        if domain.parent_domain_id == international.id
        and domain.name.strip().casefold() not in country_keys
    ]
    if unexpected:
        raise ValueError(
            f"International has unexpected children: {', '.join(sorted(unexpected))}. "
            "Resolve them explicitly; no domains will be removed or detached."
        )

    # Preflight every move, including retained descendants, before changing any record.
    changes: dict[str, list[str]] = {"created": [], "reparented": [], "unchanged": []}
    for name in COUNTRIES:
        existing = by_name.get(name.casefold(), [])
        domain = existing[0] if existing else None
        validate_parent_domain(
            international.id, domain.id if domain else None, hierarchy
        )
        action = (
            "created"
            if domain is None
            else "unchanged"
            if domain.parent_domain_id == international.id
            else "reparented"
        )
        changes[action].append(name)
    if not apply:
        return changes

    for name in changes["created"]:
        # New countries start with explicit ownership, not inherited domain authority.
        domain = Domain(
            name=name,
            description=f"Business data for {name} within International.",
            functional_owner_id=international.functional_owner_id,
            icon=international.icon,
            parent_domain_id=international.id,
        )
        db.add(domain)
        db.flush()
        db.add(
            UserDomainResponsibility(
                user_id=domain.functional_owner_id,
                domain_id=domain.id,
                role="data_domain_owner",
            )
        )
    for name in changes["reparented"]:
        # Preserve the country's identity, owner, content and responsibilities.
        domain = by_name[name.casefold()][0]
        domain.parent_domain_id = international.id
        catalogue.domain_changed(db, [domain.id])
    db.flush()
    children = list(
        db.scalars(select(Domain).where(Domain.parent_domain_id == international.id))
    )
    if (
        len(children) != len(COUNTRIES)
        or {child.name.strip().casefold() for child in children} != country_keys
    ):
        raise RuntimeError("International's country domains failed verification.")
    return changes


def main() -> None:
    """Require an explicit database target and persist only a fully verified plan."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-name", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.database_name != engine.url.database:
        parser.error("--database-name must exactly match the configured DB_NAME")
    with SessionLocal() as db:
        bind_audit_context(
            db, AuditContext.for_system("internal-maintenance", source="system")
        )
        changes = reconcile(db, apply=args.apply)
        if args.apply:
            db.commit()
        else:
            db.rollback()
    print(json.dumps({"mode": "apply" if args.apply else "dry-run", **changes}))


if __name__ == "__main__":
    main()
