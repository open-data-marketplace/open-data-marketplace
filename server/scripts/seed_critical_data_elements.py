"""Add source-defined CDEs after reference vocabulary; never overwrite governance decisions."""

import argparse
from dataclasses import dataclass
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.audit.service import set_audit_actor
from app.authorization.policy import is_admin
from app.business_terms.models.term import BusinessTerm
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.critical_data_elements import repository, service
from app.critical_data_elements.enums import CDEStatus
from app.critical_data_elements.model import CriticalDataElement
from app.critical_data_elements.schemas import CDECreate
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.users.model import User
from scripts.reference_cdes import Designation, designations, validate_definitions


@dataclass(frozen=True)
class CDESeedResult:
    # Existing scopes include manual records; skipped never means that their metadata was refreshed.
    created: int = 0
    skipped: int = 0
    unavailable: tuple[str, ...] = ()
    tag_assignments: int = 0


def _user(db: Session, username: str) -> User:
    # Resolve only a declared seed identity or the operator's explicit administrator, never scan accounts.
    matches = list(db.scalars(select(User).where(User.username == username)))
    if len(matches) != 1 or matches[0].is_disabled:
        raise RuntimeError(
            f"CDE seed requires one enabled User {username!r}; restore the reference users first."
        )
    return matches[0]


def _references(
    db: Session, plan: tuple[Designation, ...]
) -> list[tuple[Designation, BusinessTerm, Domain, User, User, User]]:
    # Resolve the authoritative source keys and validate governance before staging any CDE writes.
    from scripts.seed_reference_data import DOMAINS, username

    definitions = {item.key: item for item in DOMAINS}
    domains: dict[str, Domain] = {}
    people: dict[tuple[str, int], User] = {}
    for key in sorted({item.domain for item in plan}):
        definition = definitions[key]
        matches = list(
            db.scalars(
                select(Domain)
                .where(Domain.name == definition.name)
                .with_for_update(of=Domain)
            )
        )
        if len(matches) != 1:
            raise RuntimeError(
                f"CDE seed expected one Data Domain {definition.name!r}; run scripts.seed_reference_data first."
            )
        domains[key] = matches[0]
        for slot in sorted(
            {0, 1} | {item.steward for item in plan if item.domain == key}
        ):
            people[(key, slot)] = _user(db, username(definition, slot))
        if domains[key].functional_owner_id != people[(key, 0)].id:
            raise RuntimeError(
                f"CDE seed ownership conflict in {definition.name!r}; no ownership was changed."
            )
    targets = []
    for item in plan:
        domain = domains[item.domain]
        matches = list(
            db.scalars(
                select(BusinessTerm)
                .join(Glossary)
                .where(
                    Glossary.domain_id == domain.id,
                    Glossary.name == item.glossary,
                    BusinessTerm.name == item.term,
                )
            )
        )
        if len(matches) != 1:
            raise RuntimeError(
                f"CDE seed expected one Business Term {item.domain}/{item.glossary}/{item.term!r}; run scripts.seed_reference_data first or resolve its conflicting identity."
            )
        targets.append(
            (
                item,
                matches[0],
                domain,
                people[(item.domain, 0)],
                people[(item.domain, item.steward)],
                people[(item.domain, 1)],
            )
        )
    return targets


def seed_cdes(db: Session, administrator_username: str | None = None) -> CDESeedResult:
    # The caller owns the transaction; HTTP lifecycle services commit, so this seed uses their policy and repository primitives.
    if application_environment() == "PRODUCTION":
        raise RuntimeError("CDE demo seeds cannot run in production.")
    validate_definitions()
    plan = designations()
    references = _references(db, plan)
    administrator = (
        _user(db, administrator_username) if administrator_username else None
    )
    if administrator is not None and not is_admin(administrator):
        raise RuntimeError(
            "Enterprise CDE seed actor must already be a global administrator; no account roles were changed."
        )
    created = skipped = 0
    unavailable: list[str] = []
    pending: list[tuple[CriticalDataElement, User, Designation]] = []
    for item, term, domain, owner, steward, lead in references:
        scope = None if item.enterprise else domain.id
        existing = db.scalar(
            select(CriticalDataElement.id).where(
                CriticalDataElement.business_term_id == term.id,
                CriticalDataElement.data_domain_id == scope,
            )
        )
        if existing is not None:
            skipped += 1
            continue
        if item.enterprise and administrator is None:
            unavailable.append(
                f"Enterprise {item.domain}/{item.term}: no explicit administrator supplied; domain seed users are not global administrators."
            )
            continue
        actor = administrator if item.enterprise else lead
        assert actor is not None
        try:
            service.require_manage(
                db, actor, scope, decision=item.status != CDEStatus.PROPOSED
            )
            service.require_manage(db, steward, domain.id)
            service.require_manage(db, owner, domain.id)
            service.readable_term(db, actor, term.id)
        except HTTPException as error:
            raise RuntimeError(
                f"CDE seed lacks governance authority for {item.domain}/{item.term}; restore the declared responsibilities."
            ) from error
        if term.archived or not term.current:
            raise RuntimeError(
                f"CDE seed Term {item.domain}/{item.term} is archived or non-current; restore it explicitly before adding a designation."
            )
        data = CDECreate(
            business_term_id=term.id,
            data_domain_id=scope,
            criticality=item.criticality,
            justification=item.justification,
            business_impact=item.business_impact,
            owner_id=owner.id,
            steward_id=steward.id,
            review_date=item.review_date,
        )
        # Start as a proposal so SQLAlchemy's initial version and each subsequent decision remain consistent.
        row = CriticalDataElement(
            **data.model_dump(),
            status=CDEStatus.PROPOSED,
            created_by=actor.id,
            created_at=item.created_at,
            updated_at=item.created_at,
        )
        pending.append((row, actor, item))
    for row, actor, item in pending:
        # Preserve ordinary transactional audit receipts without inventing a separate historical audit framework.
        set_audit_actor(db, actor)
        repository.insert(db, row)
        if item.status != CDEStatus.PROPOSED:
            row.status = CDEStatus.APPROVED
            row.approved_by = actor.id
            approved_at = item.created_at + timedelta(days=2)
            row.approved_at = approved_at
            row.updated_at = approved_at
            row.row_version += 1
            db.flush()
        if item.status == CDEStatus.RETIRED:
            row.status = CDEStatus.RETIRED
            row.retired_by = actor.id
            retired_at = item.created_at + timedelta(days=14)
            row.retired_at = retired_at
            row.updated_at = retired_at
            row.row_version += 1
            db.flush()
        created += 1
    # Tags follow all designation writes in this same transaction; seed reruns preserve manual links and edits.
    from app.tags.entity_types import TagEntityType
    from scripts.seed_tags import seed_tags

    tags = seed_tags(db, (TagEntityType.CRITICAL_DATA_ELEMENT,))
    return CDESeedResult(created, skipped, tuple(unavailable), tags.assignments)


def main() -> None:
    # Match explicit database acknowledgement and confirmation used by existing demo entrypoints.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development-database", required=True)
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument(
        "--administrator-username",
        help="explicit existing global administrator for enterprise examples; never created or promoted",
    )
    args = parser.parse_args()
    if args.development_database != engine.url.database:
        raise SystemExit("Development database acknowledgement does not match DB_NAME.")
    if not args.confirm:
        raise SystemExit("Re-run with --confirm to add demo CDE designations.")
    try:
        with SessionLocal() as db, db.begin():
            result = seed_cdes(db, args.administrator_username)
    except RuntimeError as error:
        raise SystemExit(str(error)) from None
    print(
        f"CDEs: created {result.created}, preserved {result.skipped}, unavailable {len(result.unavailable)}, new Tag assignments {result.tag_assignments}."
    )
    for message in result.unavailable:
        print(f"Unavailable: {message}")


if __name__ == "__main__":
    main()
