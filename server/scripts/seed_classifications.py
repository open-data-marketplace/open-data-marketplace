"""Create only missing demo confidentiality assignments; never alter reference values or human decisions."""

import argparse
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets.model import Asset
from app.audit.service import set_audit_actor
from app.business_terms.models.term import BusinessTerm
from app.classifications import repository
from app.classifications.definitions import CLASSIFICATIONS
from app.classifications.definitions import ClassificationTargetType as Kind
from app.classifications.model import Classification, ClassificationAssignment
from app.classifications.schemas import TargetReference
from app.classifications.service import ClassificationService
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.critical_data_elements.model import CriticalDataElement
from app.data_products.model import DataProduct
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem
from app.tags.models import Tag
from app.unity_catalog.connector.mapping import qualified_name
from app.users.model import User
from scripts.reference_classifications import Decision, decisions, validate_definitions
from scripts.seed_unity_catalog_demo import CATALOG_NAME, SOURCE_CODE


@dataclass(frozen=True)
class ClassificationSeedResult:
    # Preserved rows include manually authored decisions, regardless of whether their level matches this plan.
    created: int = 0
    skipped: int = 0
    unavailable: tuple[str, ...] = ()


def resolve_target(db: Session, item: Decision) -> int | None:
    # Only declared natural keys are queried; missing dependencies are reported, while ambiguous identities fail.
    if item.kind == Kind.TAG:
        statement = select(Tag.id).where(Tag.slug == item.name)
    elif item.kind == Kind.DATA_ASSET:
        statement = (
            select(Asset.id)
            .join(SourceSystem)
            .where(
                SourceSystem.code == SOURCE_CODE,
                Asset.external_qualified_name
                == qualified_name(SOURCE_CODE, CATALOG_NAME, *item.scope, item.name),
                Asset.status != "archived",
            )
        )
    else:
        from scripts.seed_reference_data import DOMAINS

        domain_name = next(d.name for d in DOMAINS if d.key == item.scope[0])
        if item.kind == Kind.DATA_PRODUCT:
            statement = (
                select(DataProduct.id)
                .join(Domain, Domain.id == DataProduct.domain_id)
                .where(Domain.name == domain_name, DataProduct.name == item.name)
            )
        else:
            statement = (
                select(CriticalDataElement.id)
                .join(BusinessTerm)
                .join(Glossary)
                .join(Domain, Domain.id == CriticalDataElement.data_domain_id)
                .where(
                    Domain.name == domain_name,
                    Glossary.domain_id == Domain.id,
                    Glossary.name == item.scope[1],
                    BusinessTerm.name == item.name,
                    BusinessTerm.current.is_(True),
                    BusinessTerm.archived.is_(False),
                )
            )
    matches = list(db.scalars(statement))
    if len(matches) > 1:
        raise RuntimeError(
            f"Ambiguous classification seed target {item.kind}/{item.scope}/{item.name}; no decisions were overwritten."
        )
    return matches[0] if matches else None


def seed_classifications(
    db: Session, administrator_username: str
) -> ClassificationSeedResult:
    # The caller owns commit/rollback. Serialize this actor's seed executions and enforce the same global permission as the API.
    if application_environment() == "PRODUCTION":
        raise RuntimeError("Classification demo seeds cannot run in production.")
    validate_definitions()
    actor = db.scalar(
        select(User)
        .where(User.username == administrator_username)
        .with_for_update(of=User)
    )
    if actor is None or actor.is_disabled:
        raise RuntimeError(
            "Classification seed requires an explicitly named existing enabled administrator; no users were created or promoted."
        )
    service = ClassificationService(db, actor)
    service.require_assignment_management()
    levels = {row.code: row for row in db.scalars(select(Classification))}
    if {(row.code, row.name, row.rank) for row in levels.values()} != {
        (d.code, d.name, d.rank) for d in CLASSIFICATIONS
    }:
        raise RuntimeError(
            "Apply classification reference-data migrations first; the seed never repairs fixed values."
        )
    targets: list[tuple[Decision, TargetReference]] = []
    unavailable = []
    for item in decisions():
        identity = resolve_target(db, item)
        if identity is None:
            unavailable.append(
                f"Missing seeded {item.kind}/{item.scope}/{item.name}; run its existing entity seed first."
            )
        else:
            targets.append(
                (item, TargetReference(target_type=item.kind, target_id=identity))
            )
    references = {target for _, target in targets}
    service.require_targets(references)
    existing = repository.direct_assignments(db, references)
    set_audit_actor(db, actor)
    created = skipped = 0
    for item, target in targets:
        if target in existing:
            skipped += 1
            continue
        db.add(
            ClassificationAssignment(
                classification_id=levels[item.code].id,
                target_type=item.kind.value,
                target_id=target.target_id,
                created_by=actor.id,
            )
        )
        created += 1
    db.flush()
    return ClassificationSeedResult(created, skipped, tuple(unavailable))


def report(result: ClassificationSeedResult) -> None:
    # CLI diagnostics distinguish preserved human decisions from unavailable dependencies.
    print(
        f"Classifications: created {result.created}, preserved {result.skipped}, unavailable {len(result.unavailable)}."
    )
    for message in result.unavailable:
        print(f"Unavailable: {message}")
    print(
        "Source limitations: Unity Catalog seeds contain no database-type Asset; Product-Term mappings remain draft, so database and CDE-to-Asset inheritance cannot be demonstrated until independently established source relationships exist."
    )


def main() -> None:
    # Explicit database acknowledgement and administrator identity prevent accidental or fabricated privileged seeding.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development-database", required=True)
    parser.add_argument("--administrator-username", required=True)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("Classification demo seeds cannot run in production.")
    if args.development_database != engine.url.database:
        raise SystemExit("Development database acknowledgement does not match DB_NAME.")
    if not args.confirm:
        raise SystemExit("Re-run with --confirm to add demo classifications.")
    with SessionLocal() as db, db.begin():
        result = seed_classifications(db, args.administrator_username)
    report(result)


if __name__ == "__main__":
    main()
