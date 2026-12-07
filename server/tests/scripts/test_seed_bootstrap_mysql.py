"""Run the actual migrations and full seed command against fixture-owned empty PostgreSQL schemas."""

import json
import os
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.audit.model import AuditRecord
from app.authorization.policy import require_admin
from app.connectors.postgresql.configuration import PostgreSQLConnectionOptions
from app.core.credentials import decrypt_password, encrypt_password
from app.core.database import model_registry as models
from app.core.database.session import engine
from app.data_use_contracts.models import (
    DataUseContract,
    DataUseContractRevision,
)
from app.domains.model import Domain
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.users.model import User
from app.users.schemas import LoginRequest
from app.users.service import login
from scripts.reference_amlr import ADOPTIONS, ATTRIBUTES, OBJECTS
from scripts.reference_business_layer import MODELS as BUSINESS_MODELS
from scripts.reference_catalog import CATALOG, COUNTRIES
from scripts.reference_cdes import designations
from scripts.reference_data_issues import EXPECTED_STATUS
from scripts.reference_data_products import PRODUCTS as REFERENCE_PRODUCTS
from scripts.reference_domain_data_products import PRODUCTS as DOMAIN_PRODUCTS
from scripts.reference_unity_domain_catalogs import SOURCE_CODE as DOMAIN_SOURCE_CODE
from scripts.reference_use_cases import USE_CASES
from scripts.seed_application_domains_and_daps import DEFINITIONS
from scripts.seed_audit_explorer import EVENT_COUNT, SEED_PREFIX
from scripts.seed_bootstrap import (
    ADMIN_USERNAME,
    LOCAL_SOURCE_CODE,
    bootstrap_administrator,
)
from scripts.seed_reference_data import DOMAINS
from scripts.seed_unity_catalog_demo import SOURCE_CODE
from scripts.seed_unity_catalog_demo_lineage import MAPPINGS, column_qualified_name

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires dedicated PostgreSQL _test configuration",
)


@pytest.fixture
def empty_database() -> Iterator[tuple[Engine, dict[str, str]]]:
    # Subprocesses share only the unique schema owned by this fixture, never public/demo.
    from tests.conftest import isolated_catalogue

    with isolated_catalogue("bootstrap", migrate=False) as (isolated, _config):
        environment = dict(
            os.environ,
            DB_NAME=isolated.url.database or "",
            PGOPTIONS=str(isolated.url.query["options"]),
        )
        with isolated.connect() as connection:
            assert (
                connection.scalar(
                    text(
                        "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=current_schema()"
                    )
                )
                == 0
            )
        yield isolated, environment


@dataclass
class CommandResult:
    # Secret terminal output never participates in assertion representations or persisted reports.
    returncode: int
    stdout: str
    stderr: str
    generated_password: SecretStr | None = field(default=None, repr=False)


def command(environment: dict[str, str], *arguments: str) -> CommandResult:
    # Keep the initial secret only in memory, never in pytest artifacts or persistent logs.
    # The complete deployment includes thirty governed Contract scenarios in addition to every seed phase.
    timeout = 3600 if "scripts.seed_demo" in arguments else 1200
    result = subprocess.run(
        [sys.executable, *arguments],
        env=environment,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    match = re.search(r"Generated password: (\S+)", result.stdout)
    return CommandResult(
        result.returncode,
        re.sub(
            r"Generated password: .*", "Generated password: <redacted>", result.stdout
        ),
        result.stderr,
        SecretStr(match.group(1)) if match is not None else None,
    )


def assert_success(result: CommandResult) -> None:
    # Any failure diagnostic is redacted before it can reach the test report.
    output = re.sub(
        r"Generated password: .*", "Generated password: <redacted>", result.stdout
    )
    assert result.returncode == 0, output + result.stderr


def seed_command(environment: dict[str, str], *options: str) -> CommandResult:
    # The reference catalogue does not supply the country Products required by ODCS.
    return command(
        environment,
        "-m",
        "scripts.seed_reference_data",
        "--development-database",
        environment["DB_NAME"],
        "--confirm",
        "--defer-data-use-contracts",
        *options,
    )


def migrate(environment: dict[str, str]) -> None:
    # This is the documented initialization path, not ORM create_all or a migration stamp.
    assert_success(command(environment, "-m", "alembic", "upgrade", "head"))


def complete_demo_snapshot(db: Session) -> dict[str, int]:
    # Every compatible seed phase must persist its content, not merely print a success message.
    required = (
        models.User,
        models.UserDomainResponsibility,
        models.Domain,
        models.Glossary,
        models.BusinessTerm,
        models.BusinessTermRevision,
        models.BusinessTermRelationship,
        models.UseCase,
        models.UseCaseBusinessTerm,
        models.BusinessValue,
        models.ApplicationDomain,
        models.SourceSystem,
        models.SourceSystemConnection,
        models.SourceSystemSyncRun,
        models.Asset,
        models.AssetAttributeValue,
        models.AssetRelationship,
        models.DataProduct,
        models.DataProductRelease,
        models.DataProductAsset,
        models.DataProductBusinessTerm,
        models.DataProductUseCase,
        models.CriticalDataElement,
        models.Tag,
        models.TagAssignment,
        models.Classification,
        models.ClassificationAssignment,
        models.Comment,
        models.CommentRevision,
        models.DataQualityCheck,
        models.DataQualityExecution,
        models.DataQualityResult,
        models.DataQualityAssessment,
        models.DataIssue,
        models.DataIssueRevision,
        models.DataIssueSubject,
        models.DataIssueAction,
        models.DataIssueEvent,
        models.DataIssueEvidence,
        models.DataIssueQualityCondition,
        models.DataIssueQualityOccurrence,
        models.DataUseContract,
        models.DataUseContractDataProduct,
        models.DataUseContractRevision,
        models.BusinessRule,
        models.LogicalDataModel,
        models.LogicalEntity,
        models.LogicalAttribute,
        models.BusinessObjectLogicalEntityMapping,
        models.BusinessAttributeLogicalAttributeMapping,
        models.LogicalEntityAssetMapping,
        models.LogicalAttributeAssetMapping,
    )
    counts = {}
    for model in required:
        counts[model.__tablename__] = db.execute(
            select(func.count()).select_from(model)
        ).scalar_one()
        assert counts[model.__tablename__] > 0, model.__tablename__

    # Match the canonical source inventory, including all vocabulary and both Product seed families.
    assert counts["users"] == 1 + sum(len(domain.people) for domain in DOMAINS)
    assert counts["domain"] == len(DOMAINS)
    assert counts["glossary"] == (
        sum(len(items) for items in CATALOG.values())
        + len(BUSINESS_MODELS)
        + 1
        + len(ADOPTIONS)
    )
    assert counts["business_term"] == (
        sum(len(glossary.terms) for items in CATALOG.values() for glossary in items)
        + sum(len(model.objects) + len(model.attributes) for model in BUSINESS_MODELS)
        + len(OBJECTS)
        + len(ATTRIBUTES)
        + sum(len(keys) for keys in ADOPTIONS.values())
    )

    # Count published authoritative concepts separately from Collection-local references.
    for kind, expected in (
        ("business_object", 6 * len(DOMAINS) + len(OBJECTS)),
        ("business_attribute", 18 * len(DOMAINS) + len(ATTRIBUTES)),
    ):
        assert (
            db.scalar(
                select(func.count())
                .select_from(models.BusinessTerm)
                .where(
                    models.BusinessTerm.kind == kind,
                    models.BusinessTerm.published_revision_id.is_not(None),
                    models.BusinessTerm.referenced_business_concept_id.is_(None),
                )
            )
            == expected
        )
    assert db.scalar(
        select(func.count()).select_from(User).where(User.last_login_at.is_not(None))
    ) == 6 * len(DOMAINS)
    assert db.scalar(
        select(func.count()).select_from(User).where(User.is_disabled.is_(True))
    ) == len(DOMAINS)
    assert counts["use_case"] == sum(len(items) for items in USE_CASES.values())
    assert counts["application_domain"] == len(DEFINITIONS)
    assert set(db.scalars(select(SourceSystem.code))) == {
        LOCAL_SOURCE_CODE,
        SOURCE_CODE,
        DOMAIN_SOURCE_CODE,
        *(f"amlr-{key}" for key in ADOPTIONS),
    }
    assert counts["data_product"] == len(REFERENCE_PRODUCTS) + len(DOMAIN_PRODUCTS)
    assert counts["critical_data_elements"] == len(designations())
    assert (
        dict(
            db.execute(
                select(models.DataIssue.status, func.count()).group_by(
                    models.DataIssue.status
                )
            ).all()
        )
        == EXPECTED_STATUS
    )

    # Synthetic audit receipts must be durable, linked and distinct from real seed-write auditing.
    audit_ids = select(AuditRecord.id).where(
        AuditRecord.operation_id.startswith(f"{SEED_PREFIX}:")
    )
    assert (
        db.scalar(select(func.count()).select_from(audit_ids.subquery())) == EVENT_COUNT
    )
    assert (
        db.execute(select(func.count()).select_from(AuditRecord)).scalar_one()
        > EVENT_COUNT
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(models.AuditRecordSubject)
            .where(models.AuditRecordSubject.audit_record_id.in_(audit_ids))
        )
        == 48
    )

    # Check every declared column dependency, not just the presence of containment edges.
    assets = dict(
        db.execute(
            select(Asset.external_qualified_name, Asset.id)
            .join(SourceSystem)
            .where(SourceSystem.code == SOURCE_CODE)
        ).all()
    )
    assert len(assets) == 353
    expected_flows = {
        (
            assets[column_qualified_name(source)],
            assets[column_qualified_name(mapping.target)],
        )
        for mapping in MAPPINGS
        for source in mapping.sources
    }
    assert (
        set(
            db.execute(
                select(
                    AssetRelationship.source_asset_id, AssetRelationship.target_asset_id
                )
                .join(models.AssetRelationshipType)
                .where(
                    models.AssetRelationshipType.code == "data_flow",
                    AssetRelationship.source_asset_id.in_(assets.values()),
                    AssetRelationship.target_asset_id.in_(assets.values()),
                )
            ).all()
        )
        == expected_flows
    )

    # Execution/assessment history may advance on retries; catalogue identities must not multiply.
    return {
        name: count
        for name, count in counts.items()
        if name
        not in {
            "data_quality_execution",
            "data_quality_result",
            "data_quality_assessment",
            "source_system_sync_run",
        }
    }


def country_inventory(
    db: Session, *, quality_history_ends: Mapping[str, datetime] | None = None
) -> dict[str, dict[str, object]]:
    # Validate direct ownership at every layer; parent totals must not be inflated with duplicate memberships.
    result: dict[str, dict[str, object]] = {}
    international = db.scalars(
        select(Domain).where(Domain.name == "International")
    ).one()
    assert international.parent_domain_id is None
    children = list(
        db.scalars(select(Domain).where(Domain.parent_domain_id == international.id))
    )
    assert {child.name for child in children} == {country.name for country in COUNTRIES}
    source = db.scalars(
        select(SourceSystem).where(SourceSystem.code == DOMAIN_SOURCE_CODE)
    ).one()
    assert source.application_domain_id is not None
    for definition in DOMAINS:
        domain = db.scalars(select(Domain).where(Domain.name == definition.name)).one()
        assert domain.parent_domain_id == (
            international.id if definition.parent_key else None
        )
    for country in COUNTRIES:
        domain = next(child for child in children if child.name == country.name)
        assignments = list(
            db.scalars(
                select(models.UserDomainResponsibility).where(
                    models.UserDomainResponsibility.domain_id == domain.id
                )
            )
        )
        users = [db.get_one(User, assignment.user_id) for assignment in assignments]
        assert {(user.firstname, user.lastname) for user in users} == set(
            country.people
        )
        assert Counter(assignment.role for assignment in assignments) == {
            "data_domain_owner": 1,
            "lead_data_steward": 1,
            "steward": 4,
        }
        # Country Assets share a Unity source and retain their Data Domain through catalog mapping.
        country_assets = (
            Asset.source_system_id == source.id,
            Asset.effective_data_domain_id == domain.id,
        )
        assets = dict(
            db.execute(
                select(AssetType.code, func.count())
                .join(Asset, Asset.asset_type_id == AssetType.id)
                .where(*country_assets)
                .group_by(AssetType.code)
            ).all()
        )
        assert assets == {
            "catalog": 1,
            "schema": 2,
            "table": 10,
            "column": 80,
        }
        products = dict(
            db.execute(
                select(models.DataProduct.status, func.count())
                .where(models.DataProduct.domain_id == domain.id)
                .group_by(models.DataProduct.status)
            ).all()
        )
        assert products == {"published": 1, "build": 1, "design": 1}
        assert not db.scalar(
            select(func.count())
            .select_from(models.DataProduct)
            .join(User, User.id == models.DataProduct.data_product_owner_id)
            .where(
                models.DataProduct.domain_id == domain.id, User.is_disabled.is_(True)
            )
        )
        glossaries = list(
            db.scalars(
                select(models.Glossary).where(models.Glossary.domain_id == domain.id)
            )
        )
        assert sum(not glossary.is_collection for glossary in glossaries) == 2
        adoption = f"{country.name} AMLR Adoption"
        assert sum(glossary.is_collection for glossary in glossaries) == 2
        glossary_ids = [
            glossary.id for glossary in glossaries if glossary.name != adoption
        ]
        terms = dict(
            db.execute(
                select(models.BusinessTerm.kind, func.count())
                .where(models.BusinessTerm.glossary_id.in_(glossary_ids))
                .group_by(models.BusinessTerm.kind)
            ).all()
        )
        assert terms == {
            "business_term": 20,
            "business_object": 6,
            "business_attribute": 18,
        }
        mapping_counts = {}
        for kind, mapping, expected in (
            ("objects", models.BusinessObjectLogicalEntityMapping, 6),
            ("attributes", models.BusinessAttributeLogicalAttributeMapping, 18),
        ):
            count = db.scalar(
                select(func.count(func.distinct(mapping.business_term_id)))
                .join(
                    models.BusinessTerm,
                    models.BusinessTerm.id == mapping.business_term_id,
                )
                .where(
                    models.BusinessTerm.glossary_id.in_(glossary_ids),
                    mapping.status == "active",
                )
            )
            assert count == expected, (country.name, kind)
            mapping_counts[kind] = count
        cases = list(
            db.scalars(
                select(models.UseCase).where(models.UseCase.domain_id == domain.id)
            )
        )
        assert len(cases) == 4
        values = db.scalar(
            select(func.count())
            .select_from(models.BusinessValue)
            .where(models.BusinessValue.use_case_id.in_([case.id for case in cases]))
        )
        assert values == 4
        rules = db.scalar(
            select(func.count(func.distinct(models.BusinessRule.rule_key))).where(
                models.BusinessRule.data_domain_id == domain.id
            )
        )
        assert rules == 12
        cdes = db.scalar(
            select(func.count())
            .select_from(models.CriticalDataElement)
            .where(models.CriticalDataElement.data_domain_id == domain.id)
        )
        assert cdes == 4
        issues = dict(
            db.execute(
                select(models.DataIssue.status, func.count())
                .where(models.DataIssue.data_domain_id == domain.id)
                .group_by(models.DataIssue.status)
            ).all()
        )
        assert sum(issues.values()) == 6 and len(issues) >= 5
        checks = dict(
            db.execute(
                select(models.DataQualityCheck.status, func.count())
                .join(Asset, Asset.id == models.DataQualityCheck.asset_id)
                .where(*country_assets)
                .group_by(models.DataQualityCheck.status)
            ).all()
        )
        assert checks["active"] == 24
        history_query = (
            select(
                func.min(models.DataQualityResult.executed_at),
                func.max(models.DataQualityResult.executed_at),
                func.count(models.DataQualityResult.id),
            )
            .join(
                models.DataQualityCheck,
                models.DataQualityCheck.id == models.DataQualityResult.check_id,
            )
            .join(Asset, Asset.id == models.DataQualityCheck.asset_id)
            .where(*country_assets)
        )
        # Later UTC dates can append quality evidence. Compare all results in the original window.
        if quality_history_ends is not None:
            history_query = history_query.where(
                models.DataQualityResult.executed_at
                <= quality_history_ends[country.key]
            )
        history = db.execute(history_query).one()
        assert (history[1].date() - history[0].date()).days == 89
        contracts = dict(
            db.execute(
                select(DataUseContract.status, func.count())
                .where(DataUseContract.use_case_id.in_([case.id for case in cases]))
                .group_by(DataUseContract.status)
            ).all()
        )
        assert sum(contracts.values()) == 3 and len(contracts) == 3
        localized = list(
            db.scalars(
                select(Asset.description)
                .join(AssetType)
                .where(
                    *country_assets,
                    AssetType.code == "column",
                    Asset.description.contains("Local definition ("),
                )
            )
        )
        assert 0.20 <= len(localized) / 80 <= 0.35
        assert all(
            description
            and description.splitlines()[1].startswith(
                f"Local definition ({country.language}): "
            )
            for description in localized
        )
        result[country.key] = {
            "name": country.name,
            "parent": international.name,
            "governance_users": [f"{first} {last}" for first, last in country.people],
            "products": products,
            "technical_assets": assets,
            "glossaries": len(glossaries),
            "business_layer": terms,
            "logical_mappings": mapping_counts,
            "use_cases": len(cases),
            "expected_values": values,
            "business_rules": rules,
            "cdes": cdes,
            "issues": issues,
            "checks": checks,
            "quality_results": history[2],
            "history_start": history[0].isoformat(),
            "history_end": history[1].isoformat(),
            "contracts": contracts,
            "localized_columns": len(localized),
        }
    return result


def test_empty_database_complete_demo_seeds_contracts(empty_database, tmp_path: Path):
    # Exercise migration, every real seed CLI and the persisted content of the complete deployment.
    isolated, environment = empty_database
    migrate(environment)
    first = command(environment, "-m", "scripts.seed_demo", "--confirm")
    (tmp_path / "seed-first.log").write_text(first.stdout + first.stderr)
    assert_success(first)
    assert "Complete demo seed finished successfully." in first.stdout
    assert f'"created": {30 + 3 * len(COUNTRIES)}' in first.stdout
    assert '"validation_failures": 0' in first.stdout
    immutable_models = (
        models.BusinessTermRevision,
        models.DataProductRelease,
        models.DataIssueRevision,
        models.DataIssueEvent,
    )
    with Session(isolated) as db:
        catalogue = complete_demo_snapshot(db)
        countries = country_inventory(db)
        totals = {
            table.name: db.scalar(select(func.count()).select_from(table))
            for table in models.Domain.metadata.sorted_tables
        }
        (tmp_path / "country-inventory.json").write_text(
            json.dumps(
                {
                    "countries": countries,
                    "overall": totals,
                },
                indent=2,
                sort_keys=True,
            )
        )
        history = {
            model.__tablename__: db.execute(
                select(model.__table__).order_by(model.id)
            ).all()
            for model in immutable_models
        }
        assert dict(
            db.execute(
                select(DataUseContract.status, func.count()).group_by(
                    DataUseContract.status
                )
            ).all()
        ) == {
            "approved": 24 + len(COUNTRIES),
            "proposed": 4 + len(COUNTRIES),
            "rejected": 2 + len(COUNTRIES),
        }
        revisions = list(
            db.execute(
                select(
                    DataUseContractRevision.id,
                    DataUseContractRevision.odcs_yaml,
                    DataUseContractRevision.content_hash,
                ).order_by(DataUseContractRevision.id)
            )
        )
        assert revisions
        assert all(row.odcs_yaml and row.content_hash for row in revisions)

    # Keep the original quality window even if the full bootstrap crosses midnight UTC.
    quality_history_ends = {
        key: datetime.fromisoformat(str(inventory["history_end"]))
        for key, inventory in countries.items()
    }
    # A full retry must preserve catalogue content and immutable vocabulary, Issue and Contract history.
    # Default retries include user activity, the Business layer and strict vertical linkage.
    for index in range(2):
        repeated = command(
            environment,
            "-m",
            "scripts.seed_demo",
            "--confirm",
        )
        (tmp_path / f"seed-rerun-{index + 1}.log").write_text(
            repeated.stdout + repeated.stderr
        )
        assert_success(repeated)
        assert '"created": 0' in repeated.stdout
        assert f'"preserved": {30 + 3 * len(COUNTRIES)}' in repeated.stdout
    with Session(isolated) as db:
        assert complete_demo_snapshot(db) == catalogue
        assert (
            country_inventory(db, quality_history_ends=quality_history_ends)
            == countries
        )
        assert {
            model.__tablename__: db.execute(
                select(model.__table__).order_by(model.id)
            ).all()
            for model in immutable_models
        } == history
        assert (
            list(
                db.execute(
                    select(
                        DataUseContractRevision.id,
                        DataUseContractRevision.odcs_yaml,
                        DataUseContractRevision.content_hash,
                    ).order_by(DataUseContractRevision.id)
                )
            )
            == revisions
        )
    verification = command(
        environment,
        "-m",
        "scripts.seed_data_issues",
        "--database-name",
        environment["DB_NAME"],
        "--verify-only",
    )
    assert_success(verification)
    assert '"status": "PASS"' in verification.stdout


def test_complete_demo_with_vertical_linkage_is_additive_on_rerun(empty_database):
    # Exercise every real CLI on a fresh migrated MySQL catalogue, then repeat the same overlay.
    from scripts.seed_vertical_linkage import seed as seed_vertical

    isolated, environment = empty_database
    migrate(environment)
    options = (
        "-m",
        "scripts.seed_demo",
        "--confirm",
    )
    first = command(environment, *options)
    assert_success(first)
    assert '"minimum_met": true' in first.stdout
    stable_models = (
        models.BusinessTerm,
        models.BusinessTermRevision,
        models.LogicalDataModel,
        models.LogicalEntity,
        models.LogicalAttribute,
        models.BusinessObjectLogicalEntityMapping,
        models.BusinessAttributeLogicalAttributeMapping,
        models.LogicalEntityAssetMapping,
        models.LogicalAttributeAssetMapping,
        models.DataProductRelease,
        models.DataIssueRevision,
        models.DataUseContractRevision,
    )
    with Session(isolated) as db:
        before = {
            model.__tablename__: db.execute(
                select(model.__table__).order_by(model.id)
            ).all()
            for model in stable_models
        }
        asset_ids = set(db.scalars(select(Asset.id)))
        # AMLR adds independent logical mappings alongside the core domain portfolio.
        for mapping, expected in (
            (
                models.BusinessObjectLogicalEntityMapping,
                sum(len(m.objects) for m in BUSINESS_MODELS),
            ),
            (
                models.BusinessAttributeLogicalAttributeMapping,
                sum(len(m.attributes) for m in BUSINESS_MODELS),
            ),
        ):
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(mapping)
                    .join(
                        models.BusinessTerm,
                        models.BusinessTerm.id == mapping.business_term_id,
                    )
                    .join(
                        models.Glossary,
                        models.Glossary.id == models.BusinessTerm.glossary_id,
                    )
                    .where(
                        models.Glossary.name != "AMLR",
                        ~models.Glossary.name.endswith(" AMLR Adoption"),
                    )
                )
                == expected
            )
    second = command(environment, *options)
    assert_success(second)
    with Session(isolated) as db:
        assert {
            model.__tablename__: db.execute(
                select(model.__table__).order_by(model.id)
            ).all()
            for model in stable_models
        } == before
        assert set(db.scalars(select(Asset.id))) == asset_ids
        db.commit()
        report = seed_vertical(db, allow_partial=True, dry_run=True)
        assert not any(report.mappings_created.values())
        assert sum(d.complete_objects for d in report.domains) == sum(
            len(model.objects) for model in BUSINESS_MODELS
        )
        assert sum(d.complete_attributes for d in report.domains) == sum(
            len(model.attributes) for model in BUSINESS_MODELS
        )


def test_empty_database_full_seed_and_rerun(empty_database):
    isolated, environment = empty_database
    # The seed refuses an unmigrated schema without creating any application tables or accounts.
    unmigrated = seed_command(environment)
    assert unmigrated.returncode != 0
    assert "migration required" in unmigrated.stderr
    assert unmigrated.generated_password is None
    migrate(environment)
    first = seed_command(environment)
    assert_success(first)
    assert first.generated_password is not None, (
        "Initial password must appear after Administrator commit"
    )
    password = first.generated_password.get_secret_value()
    assert (
        first.stdout.index("Initial Administrator committed")
        < first.stdout.index("Local PostgreSQL Source System committed")
        < first.stdout.index("Assets persisted before remaining seeds")
        < first.stdout.index("CDEs:")
    )
    with Session(isolated) as db:
        # Verify actual authentication and authorization, not just a role-shaped response fixture.
        john = login(LoginRequest(username=ADMIN_USERNAME, password=password), db)
        require_admin(john)
        assert db.scalar(select(User.id).order_by(User.id).limit(1)) == john.id
        saved_hash = john.password
        assert saved_hash != password
        source = db.scalar(select(SourceSystem).order_by(SourceSystem.id).limit(1))
        assert source is not None
        assert source.source_type == "postgresql"
        assert source.application_owner_id == john.id
        assert source.data_domain_id is None and source.application_domain_id is None
        assert (
            db.scalar(
                select(AuditRecord.user_id).where(
                    AuditRecord.object_type == "source_system",
                    AuditRecord.operation == "create",
                )
            )
            == john.id
        )
        assert source.connection is not None
        connection = db.get_one(SourceSystemConnection, source.connection.id)
        assert (
            connection.host,
            connection.port,
            connection.database_name,
            connection.username,
        ) == (
            engine.url.host,
            engine.url.port or 5432,
            environment["DB_NAME"],
            engine.url.username,
        )
        assert connection.connector_type == "postgresql"
        schema_name = db.scalar(text("SELECT current_schema()"))
        assert (
            connection.connection_options_json
            == PostgreSQLConnectionOptions(schemas=[schema_name]).model_dump()
        )
        assert connection.encrypted_password is not None
        assert (
            decrypt_password(connection.encrypted_password).get_secret_value()
            == engine.url.password
        )
        credential_version = connection.credential_version
        run = db.scalar(
            select(SourceSystemSyncRun).order_by(SourceSystemSyncRun.id).limit(1)
        )
        assert run is not None and run.status == "succeeded"
        assert run.completed_at is not None
        first_domain_at = db.scalar(
            select(Domain.created_at).order_by(Domain.created_at).limit(1)
        )
        assert first_domain_at is not None
        # PostgreSQL retains microseconds; the ordered terminal evidence also covers the exact bootstrap gate.
        assert first_domain_at >= run.completed_at.replace(microsecond=0)
        # Scanner discovers every eligible table, view and column, including migration bookkeeping.
        expected_tables = set(
            db.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
                )
            ).scalars()
        )
        expected_views = set(
            db.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() AND table_type = 'VIEW'"
                )
            ).scalars()
        )
        expected_columns = set(
            db.execute(
                text(
                    "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = current_schema()"
                )
            )
        )
        assets = list(
            db.scalars(select(Asset).where(Asset.source_system_id == source.id))
        )
        kinds = {kind.id: kind.code for kind in db.scalars(select(AssetType))}
        from urllib.parse import unquote, urlsplit

        paths: list[tuple[str, list[str]]] = []
        for asset in assets:
            assert asset.external_qualified_name is not None
            parts = [
                unquote(part)
                for part in urlsplit(asset.external_qualified_name)
                .path.strip("/")
                .split("/")
            ]
            paths.append((kinds[asset.asset_type_id], parts))
        # PostgreSQL identities retain database and schema before each relation or column name.
        schema = db.scalar(text("SELECT current_schema()"))
        assert {tuple(parts) for kind, parts in paths if kind == "database"} == {
            (environment["DB_NAME"],)
        }
        assert {tuple(parts) for kind, parts in paths if kind == "schema"} == {
            (environment["DB_NAME"], schema)
        }
        assert {parts[2] for kind, parts in paths if kind == "table"} == expected_tables
        assert {parts[2] for kind, parts in paths if kind == "view"} == expected_views
        assert {
            (parts[2], parts[3]) for kind, parts in paths if kind == "column"
        } == expected_columns
        source_asset_ids = {asset.id for asset in assets}
        # Synthetic reference Sources and their Assets must also retain their identities on retries.
        source_ids = set(db.scalars(select(SourceSystem.id)))
        catalogue_asset_ids = set(db.scalars(select(Asset.id)))
        relationship_identities = set(
            db.execute(
                select(
                    AssetRelationship.source_asset_id,
                    AssetRelationship.target_asset_id,
                    AssetRelationship.relationship_type_id,
                )
            )
        )
        # Bootstrap containment is checked independently of other seeded Sources and lineage.
        assert db.scalar(
            select(func.count())
            .select_from(AssetRelationship)
            .join(AssetRelationshipType)
            .where(
                AssetRelationshipType.code == "contains",
                AssetRelationship.source_asset_id.in_(source_asset_ids),
                AssetRelationship.target_asset_id.in_(source_asset_ids),
            )
        ) == 1 + len(expected_tables) + len(expected_views) + len(expected_columns)
        assert db.scalar(select(func.count()).select_from(Domain)) == len(DOMAINS)
        assert db.scalar(select(func.count()).select_from(User)) == 1 + 6 * len(DOMAINS)
        assert all(password not in value for value in db.scalars(select(User.password)))
        assert all(
            password not in value
            for value in db.scalars(select(AuditRecord.description))
        )
    second = seed_command(environment)
    assert_success(second)
    assert "Generated password:" not in second.stdout
    assert "password unchanged" in second.stdout
    # A display-name or new-code variation cannot duplicate the same endpoint registration.
    duplicate = seed_command(environment, "--source-system-code", "another_local_code")
    assert duplicate.returncode != 0
    assert "already registered under another Source System code" in duplicate.stderr
    with Session(isolated) as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1 + 6 * len(DOMAINS)
        assert set(db.scalars(select(SourceSystem.id))) == source_ids
        assert (
            db.scalar(select(User.password).where(User.username == ADMIN_USERNAME))
            == saved_hash
        )
        assert (
            db.scalar(select(SourceSystemConnection.credential_version))
            == credential_version
        )
        assert set(db.scalars(select(Asset.id))) == catalogue_asset_ids
        assert (
            set(
                db.execute(
                    select(
                        AssetRelationship.source_asset_id,
                        AssetRelationship.target_asset_id,
                        AssetRelationship.relationship_type_id,
                    )
                )
            )
            == relationship_identities
        )


def test_scan_timeout_stops_later_seeds_and_allows_retry(empty_database):
    # A real subprocess deadline tests termination, durable failure evidence and safe corrected rerun.
    isolated, environment = empty_database
    migrate(environment)
    result = seed_command(environment, "--bootstrap-scan-timeout", "0.001")
    assert result.returncode != 0
    assert "bootstrap_timeout" in result.stderr
    with Session(isolated) as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1
        assert db.scalar(select(func.count()).select_from(Domain)) == 0
        assert db.scalar(select(SourceSystemSyncRun.status)) == "failed"
    # A nonexistent role is rejected even by disposable PostgreSQL hosts configured for trust authentication.
    bad_password = uuid4().hex
    with Session(isolated) as db, db.begin():
        connection = db.scalar(select(SourceSystemConnection))
        assert connection is not None
        connection.username = f"missing_{uuid4().hex}"
        connection.encrypted_password = encrypt_password(SecretStr(bad_password))
    failed_scan = command(
        environment,
        "-c",
        "from scripts.seed_bootstrap import scan_local_source; "
        "from app.core.database.session import SessionLocal; "
        "from app.source_systems.model import SourceSystem; "
        "from sqlalchemy import select; "
        "db=SessionLocal(); source_id=db.scalar(select(SourceSystem.id)); db.close(); "
        "scan_local_source(source_id, 60)",
    )
    assert failed_scan.returncode != 0
    assert "Later seeds were not started" in failed_scan.stderr
    assert bad_password not in failed_scan.stdout + failed_scan.stderr
    with Session(isolated) as db:
        assert db.scalar(select(func.count()).select_from(Domain)) == 0
        failed_run = db.scalars(
            select(SourceSystemSyncRun).order_by(SourceSystemSyncRun.id.desc())
        ).first()
        assert failed_run is not None and failed_run.status == "failed"
        # libpq may report a rejected login without an authentication SQLSTATE.
        assert failed_run.error_code in {
            "authentication_failed",
            "connection_unavailable",
        }
    repaired = seed_command(environment)
    assert_success(repaired)
    assert "Generated password:" not in repaired.stdout


def test_bad_database_credentials_stop_without_later_seeds(empty_database):
    # Actual database authentication rejection must return nonzero without leaking the rejected secret.
    isolated, environment = empty_database
    migrate(environment)
    bad_password = uuid4().hex + "@%:/!"
    result = seed_command(
        dict(environment, DB_USER=f"missing_{uuid4().hex}", DB_PASSWORD=bad_password)
    )
    assert result.returncode != 0
    assert bad_password not in result.stdout + result.stderr
    with Session(isolated) as db:
        assert db.scalar(select(func.count()).select_from(User)) == 0
        assert db.scalar(select(func.count()).select_from(Domain)) == 0


def test_existing_unprivileged_identity_is_not_elevated(empty_database, capsys):
    # An identity collision is never implicit authorization to promote or enable an existing account.
    isolated, environment = empty_database
    migrate(environment)
    with Session(isolated) as db, db.begin():
        db.add(
            User(
                username=ADMIN_USERNAME,
                email="john.doe@example.test",
                firstname="John",
                lastname="Doe",
                password="unchanged-hash",
                role="guest",
            )
        )
    with pytest.raises(RuntimeError, match="reconcile"):
        bootstrap_administrator(sessionmaker(bind=isolated))
    assert "Generated password:" not in capsys.readouterr().out
    with Session(isolated) as db:
        assert db.scalar(select(User.role)) == "guest"
        assert db.scalar(select(User.password)) == "unchanged-hash"
