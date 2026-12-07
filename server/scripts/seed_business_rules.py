"""Add domain-specific Business Rules after logical models and DQ evidence."""

from __future__ import annotations

import argparse
import json
import logging
from collections import Counter, defaultdict
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets.model import Asset
from app.audit.context import AuditContext, bind_audit_context
from app.business_rules.model import (
    BusinessRule,
    BusinessRuleDataQualityCheck,
    BusinessRuleLogicalAttribute,
    BusinessRuleLogicalEntity,
)
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.data_quality.model import DataQualityCheck
from app.domains.model import Domain
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
)
from app.source_systems.model import SourceSystem
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.progress import announce
from scripts.reference_business_rules import (
    DISCLAIMER,
    PORTFOLIOS,
    PREFIX,
    AttributeKey,
    EntityKey,
    RuleDefinition,
    rule_key,
    validate_definitions,
)
from scripts.reference_domain_data_quality import (
    DOMAIN_DQ_PROFILES,
    RuleSpec,
    rule_specs,
    selected_indices,
)
from scripts.seed_application_domains_and_daps import DEFINITIONS as DAPS
from scripts.seed_bootstrap import ADMIN_USERNAME
from scripts.seed_dap_technical_assets import (
    BASE_DOMAIN_ASSETS,
    SEED_METADATA_KEY,
    SEED_VERSION,
    _columns_for_table,
    _qualified_name,
)
from scripts.seed_domain_data_quality import INSTANCE, MARKER, PROVIDER, _identity
from scripts.seed_logical_data_models import EXTERNAL_SOURCE
from scripts.seed_reference_data import DOMAINS, username

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Accountability:
    domain_id: int
    owner_id: int
    steward_id: int
    creator_id: int


@dataclass(frozen=True)
class Links:
    entities: tuple[int, ...]
    attributes: tuple[int, ...]
    checks: tuple[int, ...]


def check_candidates() -> dict[tuple[str, str, str], tuple[str, RuleSpec]]:
    """Reuse the provider's actual selected tables and predicates, not name guesses."""
    sources = {dap.domain_key: dap.source_system_code for dap in DAPS}
    result = {}
    for definition in BASE_DOMAIN_ASSETS:
        profile = DOMAIN_DQ_PROFILES[definition.domain_key]
        for index, count, scenario in zip(
            selected_indices(len(definition.tables), len(profile.check_counts)),
            profile.check_counts,
            profile.scenarios,
            strict=True,
        ):
            table = definition.tables[index]
            qualified = _qualified_name(
                sources[definition.domain_key],
                definition.catalog_name,
                definition.schemas[table.schema_index],
                table.name,
            )
            for spec in rule_specs(
                table.name, _columns_for_table(table, index), count, scenario
            ):
                result[definition.domain_key, table.name, spec.key] = (qualified, spec)
    return result


def _accountability(db: Session) -> dict[str, Accountability]:
    """Resolve mandatory Domain custody and the canonical lead's real responsibility."""
    creator = db.scalar(select(User).where(User.username == ADMIN_USERNAME))
    if creator is None or creator.is_disabled:
        raise RuntimeError(
            "Business Rule seed requires the enabled seed administrator."
        )
    result = {}
    for definition in DOMAINS:
        domain = db.scalar(select(Domain).where(Domain.name == definition.name))
        if domain is None:
            raise RuntimeError(
                f"Missing Data Domain {definition.name!r}; seed reference data first."
            )
        owner = (
            db.get(User, domain.functional_owner_id)
            if domain.functional_owner_id
            else None
        )
        steward = db.scalar(
            select(User)
            .join(
                UserDomainResponsibility,
                UserDomainResponsibility.user_id == User.id,
            )
            .where(
                User.username == username(definition, 1),
                UserDomainResponsibility.domain_id == domain.id,
                UserDomainResponsibility.role == "lead_data_steward",
            )
        )
        if owner is None or owner.is_disabled or steward is None or steward.is_disabled:
            raise RuntimeError(
                f"Missing enabled owner or canonical lead steward for {definition.name!r}."
            )
        result[definition.key] = Accountability(
            domain.id, owner.id, steward.id, creator.id
        )
    return result


def _logical_targets(
    db: Session,
) -> tuple[dict[EntityKey, int], dict[AttributeKey, int]]:
    """Only select published, seed-owned hierarchies using fully qualified codes."""
    entities = {
        (model, entity): identifier
        for model, entity, identifier in db.execute(
            select(LogicalDataModel.code, LogicalEntity.code, LogicalEntity.id)
            .join(
                LogicalEntity,
                LogicalEntity.logical_data_model_id == LogicalDataModel.id,
            )
            .where(
                LogicalDataModel.external_source == EXTERNAL_SOURCE,
                LogicalDataModel.status == "published",
                LogicalEntity.status == "published",
                LogicalEntity.external_key
                == func.concat(
                    "entity:", LogicalDataModel.code, ":", LogicalEntity.code
                ),
            )
        )
    }
    attributes = {
        (model, entity, code): identifier
        for model, entity, code, identifier in db.execute(
            select(
                LogicalDataModel.code,
                LogicalEntity.code,
                LogicalAttribute.code,
                LogicalAttribute.id,
            )
            .join(
                LogicalEntity,
                LogicalEntity.logical_data_model_id == LogicalDataModel.id,
            )
            .join(
                LogicalAttribute, LogicalAttribute.logical_entity_id == LogicalEntity.id
            )
            .where(
                LogicalDataModel.external_source == EXTERNAL_SOURCE,
                LogicalEntity.external_key
                == func.concat(
                    "entity:", LogicalDataModel.code, ":", LogicalEntity.code
                ),
                LogicalAttribute.external_key
                == func.concat(
                    "attribute:",
                    LogicalDataModel.code,
                    ":",
                    LogicalEntity.code,
                    ":",
                    LogicalAttribute.code,
                ),
                LogicalDataModel.status == "published",
                LogicalEntity.status == "published",
                LogicalAttribute.status == "published",
            )
        )
    }
    return entities, attributes


def _check_targets(
    db: Session, accounts: dict[str, Accountability]
) -> dict[tuple[str, str, str], int]:
    """Require source-scoped Check identity and exact existing implementation semantics."""
    candidates = check_candidates()
    requested = {
        (domain, *key)
        for domain, rules in PORTFOLIOS.items()
        for rule in rules
        for key in rule.checks
    }
    if not requested <= candidates.keys():
        raise ValueError(
            f"Unknown demo Check references: {sorted(requested - candidates.keys())}."
        )
    sources = {dap.domain_key: dap.source_system_code for dap in DAPS}
    assets = {
        (code, asset.external_qualified_name): (asset, domain_id)
        for asset, code, domain_id in db.execute(
            select(Asset, SourceSystem.code, Asset.effective_domain_id)
            .join(SourceSystem, SourceSystem.id == Asset.source_system_id)
            .where(SourceSystem.code.in_(sources.values()))
        )
    }
    checks = {
        (check.asset_id, check.external_check_id): check
        for check in db.scalars(
            select(DataQualityCheck).where(
                DataQualityCheck.provider == PROVIDER,
                DataQualityCheck.external_instance == INSTANCE,
            )
        )
    }
    result = {}
    for key in sorted(requested):
        domain, _, _ = key
        qualified, spec = candidates[key]
        found = assets.get((sources[domain], qualified))
        if found is None:
            logger.warning("Optional Check Asset unavailable: %s", qualified)
            continue
        asset, domain_id = found
        check = checks.get((asset.id, _identity(asset, spec)))
        if check is None:
            logger.warning("Optional Check unavailable: %s", "/".join(key))
            continue
        if (
            domain_id != accounts[domain].domain_id
            or (asset.metadata_json or {}).get(SEED_METADATA_KEY) != SEED_VERSION
            or asset.status != "active"
            or check.name != spec.name
            or check.definition != spec.definition
            or check.check_type != spec.check_type
            or check.description != MARKER
            or check.status != spec.status
        ):
            logger.warning(
                "Optional Check identity/semantics conflict; not mapped: %s",
                "/".join(key),
            )
            continue
        result[key] = check.id
    return result


def _links(
    domain: str,
    definition: RuleDefinition,
    entities: dict[EntityKey, int],
    attributes: dict[AttributeKey, int],
    checks: dict[tuple[str, str, str], int],
) -> Links:
    """Keep optional gaps explicit, with no inferred entity or parent associations."""
    entity_ids = []
    attribute_ids = []
    check_ids = []
    for key in definition.entities:
        if key in entities:
            entity_ids.append(entities[key])
        else:
            logger.warning(
                "Optional Logical Entity unavailable for %s: %s", definition.key, key
            )
    for attribute in definition.attributes:
        if attribute in attributes:
            attribute_ids.append(attributes[attribute])
        else:
            logger.warning(
                "Optional Logical Attribute unavailable for %s: %s",
                definition.key,
                attribute,
            )
    for check in definition.checks:
        scoped = (domain, *check)
        if scoped in checks:
            check_ids.append(checks[scoped])
        else:
            logger.warning("Optional Check unmapped for %s: %s", definition.key, scoped)
    return Links(tuple(entity_ids), tuple(attribute_ids), tuple(check_ids))


def _values(
    domain: str, definition: RuleDefinition, account: Accountability
) -> dict[str, object]:
    return {
        "rule_key": rule_key(domain, definition),
        "version": 1,
        "code": rule_key(domain, definition),
        "name": definition.name,
        "description": f"{DISCLAIMER} {definition.requirement}",
        "expression": definition.requirement,
        "expression_language": "natural_language",
        "rule_type": definition.rule_type,
        "severity": definition.severity,
        "status": "published",
        "data_domain_id": account.domain_id,
        "owner_id": account.owner_id,
        "steward_id": account.steward_id,
        "created_by_id": account.creator_id,
        "previous_version_id": None,
        "change_reason": "Initial illustrative domain governance portfolio.",
    }


def _existing_links(db: Session) -> dict[int, Links]:
    """Read every version's explicit associations for preservation and actual metrics."""
    entities: dict[int, list[int]] = defaultdict(list)
    attributes: dict[int, list[int]] = defaultdict(list)
    checks: dict[int, list[int]] = defaultdict(list)
    for rule_id, target in db.execute(
        select(
            BusinessRuleLogicalEntity.business_rule_id,
            BusinessRuleLogicalEntity.logical_entity_id,
        )
        .join(BusinessRule)
        .where(BusinessRule.rule_key.startswith(PREFIX, autoescape=True))
    ):
        entities[rule_id].append(target)
    for rule_id, target in db.execute(
        select(
            BusinessRuleLogicalAttribute.business_rule_id,
            BusinessRuleLogicalAttribute.logical_attribute_id,
        )
        .join(BusinessRule)
        .where(BusinessRule.rule_key.startswith(PREFIX, autoescape=True))
    ):
        attributes[rule_id].append(target)
    for rule_id, target in db.execute(
        select(
            BusinessRuleDataQualityCheck.business_rule_id,
            BusinessRuleDataQualityCheck.data_quality_check_id,
        )
        .join(BusinessRule)
        .where(BusinessRule.rule_key.startswith(PREFIX, autoescape=True))
    ):
        checks[rule_id].append(target)
    return {
        identifier: Links(
            tuple(sorted(entities[identifier])),
            tuple(sorted(attributes[identifier])),
            tuple(sorted(checks[identifier])),
        )
        for identifier in entities.keys() | attributes.keys() | checks.keys()
    }


def _same_links(left: Links, right: Links) -> bool:
    return (set(left.entities), set(left.attributes), set(left.checks)) == (
        set(right.entities),
        set(right.attributes),
        set(right.checks),
    )


def _report(
    db: Session, accounts: dict[str, Accountability]
) -> list[dict[str, object]]:
    """Count logical Rules by key and relationships on actual latest snapshots."""
    snapshots: dict[str, list[BusinessRule]] = defaultdict(list)
    for row in db.scalars(
        select(BusinessRule).where(
            BusinessRule.rule_key.startswith(PREFIX, autoescape=True)
        )
    ):
        snapshots[row.rule_key].append(row)
    links = _existing_links(db)
    report = []
    for domain, definitions in PORTFOLIOS.items():
        latest = []
        versions = []
        for definition in definitions:
            history = sorted(
                snapshots[rule_key(domain, definition)], key=lambda row: row.version
            )
            if (
                not history
                or history[0].version != 1
                or history[0].previous_version_id is not None
            ):
                raise RuntimeError(
                    f"Invalid demo version baseline for {domain}/{definition.key}."
                )
            if history[-1].data_domain_id != accounts[domain].domain_id:
                raise RuntimeError(
                    f"Latest demo Rule moved out of {domain}; preserving curated history."
                )
            versions.extend(history)
            latest.append(history[-1])
        if not 10 <= len(latest) <= 15:
            raise RuntimeError(f"Invalid logical Rule count for {domain}.")
        latest_links = [links.get(row.id, Links((), (), ())) for row in latest]
        version_links = [links.get(row.id, Links((), (), ())) for row in versions]
        report.append(
            {
                "domain": domain,
                "logical_rules": len(latest),
                "version_rows": len(versions),
                "published": sum(row.status == "published" for row in latest),
                "draft": sum(row.status == "draft" for row in latest),
                "retired": sum(row.status == "retired" for row in latest),
                "rules_with_entities": sum(
                    bool(link.entities) for link in latest_links
                ),
                "rules_with_attributes": sum(
                    bool(link.attributes) for link in latest_links
                ),
                "rules_with_checks": sum(bool(link.checks) for link in latest_links),
                "rules_without_checks": sum(not link.checks for link in latest_links),
                "entity_links": sum(len(link.entities) for link in version_links),
                "attribute_links": sum(len(link.attributes) for link in version_links),
                "check_links": sum(len(link.checks) for link in version_links),
                "rule_types": dict(
                    sorted(Counter(row.rule_type for row in latest).items())
                ),
                "severities": dict(
                    sorted(Counter(row.severity for row in latest).items())
                ),
            }
        )
    return report


def seed(db: Session) -> dict[str, object]:
    """Insert only missing complete v1 snapshots; refuse content or link drift atomically."""
    if db.in_transaction():
        raise RuntimeError("Business Rule seed requires an idle session.")
    validate_definitions()
    with db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        accounts = _accountability(db)
        entities, attributes = _logical_targets(db)
        checks = _check_targets(db, accounts)
        expected = {
            rule_key(domain, rule)
            for domain, rules in PORTFOLIOS.items()
            for rule in rules
        }
        existing: dict[str, list[BusinessRule]] = defaultdict(list)
        for row in db.scalars(
            select(BusinessRule).where(
                BusinessRule.rule_key.startswith(PREFIX, autoescape=True)
            )
        ):
            existing[row.rule_key].append(row)
        if existing.keys() - expected:
            raise RuntimeError(
                "Unexpected demo-owned Rule keys; preserving existing portfolio."
            )
        existing_links = _existing_links(db)
        created = 0
        for domain, definitions in PORTFOLIOS.items():
            announce(
                f"Business Rules: {domain}, {len(definitions)} governed requirements"
            )
            for definition in definitions:
                values = _values(domain, definition, accounts[domain])
                targets = _links(domain, definition, entities, attributes, checks)
                history = existing.get(rule_key(domain, definition), [])
                baseline = next((row for row in history if row.version == 1), None)
                if history:
                    differences = [
                        field
                        for field, value in values.items()
                        if baseline is None or getattr(baseline, field) != value
                    ]
                    if (
                        baseline is None
                        or differences
                        or not _same_links(
                            existing_links.get(baseline.id, Links((), (), ())), targets
                        )
                    ):
                        raise RuntimeError(
                            f"Seed-owned Rule {rule_key(domain, definition)} was curated or optional targets changed; preserving it and stopping."
                        )
                    continue
                row = BusinessRule(**values)
                db.add(row)
                db.flush()
                db.add_all(
                    [
                        *(
                            BusinessRuleLogicalEntity(
                                business_rule_id=row.id, logical_entity_id=identifier
                            )
                            for identifier in targets.entities
                        ),
                        *(
                            BusinessRuleLogicalAttribute(
                                business_rule_id=row.id, logical_attribute_id=identifier
                            )
                            for identifier in targets.attributes
                        ),
                        *(
                            BusinessRuleDataQualityCheck(
                                business_rule_id=row.id,
                                data_quality_check_id=identifier,
                            )
                            for identifier in targets.checks
                        ),
                    ]
                )
                created += 1
            db.flush()
        report = _report(db, accounts)
    return {"created": created, "domains": report}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-name",
        required=True,
        help="acknowledge the exact configured database",
    )
    parser.add_argument(
        "--confirm", action="store_true", help="write illustrative Business Rules"
    )
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("Business Rule demo seed cannot run in production.")
    if not engine.url.database or args.database_name != engine.url.database:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    if not args.confirm:
        raise SystemExit(f"Would seed {args.database_name!r}. Re-run with --confirm.")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        with SessionLocal() as db:
            report = seed(db)
    except (RuntimeError, ValueError, IntegrityError) as error:
        raise SystemExit(f"Business Rule demo seed stopped: {error}") from None
    print(json.dumps(report, indent=2, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
