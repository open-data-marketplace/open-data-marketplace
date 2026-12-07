"""Prepare reusable real-API publication walkthroughs only in an isolated PostgreSQL *_test database."""

import argparse
import json
import os
import re
import secrets
import stat
from datetime import date
from pathlib import Path
from uuid import uuid4

import yaml
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from pydantic import JsonValue, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

# Register every relationship target before fixture services construct ORM loaders.
from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets import relationship_service
from app.assets import service as asset_service
from app.assets.model import Asset, AssetRelationshipType, AssetType
from app.assets.schemas import AssetCreate, AssetRelationshipCreate
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.core.security import hash_password, verify_password
from app.data_products import publication_service as publishing
from app.data_products import service as product_service
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.data_products.publication_schemas import (
    PublicationRequest,
    PublishRequest,
    ReleaseProvenance,
    ReleaseResponse,
    UiPublicationRequest,
)
from app.data_products.schemas import (
    DataProductOwnershipAcknowledgement,
    DataProductWrite,
)
from app.data_use_contracts.models import DataUseContract
from app.data_use_contracts.schemas import DataUseContractCreate
from app.data_use_contracts.service import create_data_use_contract
from app.domains.model import Domain
from app.domains.schemas import DomainWrite
from app.domains.service import create_domain
from app.source_systems.schemas import SourceSystemCreate
from app.source_systems.service import create_source_system
from app.use_cases.model import UseCase, UseCaseActivity
from app.use_cases.schemas import UseCaseWrite
from app.use_cases.service import create_use_case
from app.users.model import User

SERVER = Path(__file__).resolve().parents[1]
MANIFEST = TypeAdapter(dict[str, JsonValue])


def require_isolated_database(database: str) -> None:
    # Naming alone is insufficient: the operator must explicitly select the configured test schema in non-production.
    if (
        application_environment() == "PRODUCTION"
        or engine.dialect.name != "postgresql"
        or re.fullmatch(r"[A-Za-z0-9_]+_test", database) is None
        or engine.url.database != database
    ):
        raise RuntimeError(
            "Publication fixtures require an explicit matching isolated PostgreSQL *_test database outside production."
        )


def private_manifest_path(path: Path) -> Path:
    # Credential manifests may use the ignored workspace output or the established server output.
    expanded = path.expanduser()
    if expanded.is_symlink():
        raise RuntimeError("The publication manifest must not be a symbolic link.")
    resolved = expanded.resolve()
    if resolved.is_relative_to(SERVER.parent) and not any(
        resolved.is_relative_to(root / "test-results")
        for root in (SERVER.parent, SERVER)
    ):
        raise RuntimeError(
            "Use test-results, server/test-results or a private path outside the repository for the credential manifest."
        )
    return resolved


def read_manifest(path: Path, database: str) -> dict[str, JsonValue] | None:
    # A prior verified fixture manifest is reused without changing its IDs, credentials or extra caller metadata.
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise RuntimeError("The publication manifest must be a regular private file.")
    with os.fdopen(descriptor) as stream:
        os.fchmod(stream.fileno(), 0o600)
        try:
            result = MANIFEST.validate_python(json.load(stream))
        except (json.JSONDecodeError, ValidationError):
            raise RuntimeError(
                "The existing publication manifest is invalid; choose a new manifest path."
            ) from None
    if result.get("schema") != database:
        raise RuntimeError(
            "The existing publication manifest belongs to another database."
        )
    return result


def write_manifest(path: Path, value: dict[str, JsonValue]) -> None:
    # Exclusive creation and private permissions prevent credential overwrites and accidental publication.
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    descriptor = os.open(
        path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(descriptor, "w") as stream:
        os.fchmod(stream.fileno(), 0o600)
        json.dump(value, stream, indent=2)
        stream.write("\n")


def verify_existing_manifest(db: Session, manifest: dict[str, JsonValue]) -> None:
    # A manifest is not a permission to silently recreate missing fixtures or overwrite changed login credentials.
    products, users = manifest.get("products"), manifest.get("users")
    if (
        not isinstance(products, dict)
        or not isinstance(users, dict)
        or not products
        or not users
    ):
        raise RuntimeError(
            "The existing publication manifest has no verified fixture identities."
        )
    for key, model in (
        ("products", DataProduct),
        ("assets", Asset),
        ("releases", DataProductRelease),
    ):
        identities = manifest.get(key)
        if not isinstance(identities, dict) or not identities:
            raise RuntimeError(
                "The existing publication manifest has incomplete fixture references."
            )
        for identity in identities.values():
            if (
                not isinstance(identity, int)
                or isinstance(identity, bool)
                or db.get(model, identity) is None
            ):
                raise RuntimeError(
                    "A manifested record is missing; choose a new manifest path to create additional fixtures."
                )
    for key, model in (
        ("domain_id", Domain),
        ("use_case_id", UseCase),
        ("contract_id", DataUseContract),
    ):
        identity = manifest.get(key)
        if (
            not isinstance(identity, int)
            or isinstance(identity, bool)
            or db.get(model, identity) is None
        ):
            raise RuntimeError(
                "A manifested record is missing; choose a new manifest path to create additional fixtures."
            )
    for login in users.values():
        if not isinstance(login, dict):
            raise RuntimeError(
                "The existing publication manifest has invalid login references."
            )
        username, password = login.get("username"), login.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            raise RuntimeError(
                "The existing publication manifest has invalid login references."
            )
        user = db.scalar(select(User).where(User.username == username))
        if (
            user is None
            or user.is_disabled
            or not verify_password(password, user.password)
        ):
            raise RuntimeError(
                "A manifested login is unavailable; choose a new manifest path."
            )
    # Reuse requires valid publication evidence, not just surviving catalogue identifiers.
    publisher_login = users.get("publisher")
    release_ids = manifest.get("releases")
    if not isinstance(publisher_login, dict) or not isinstance(release_ids, dict):
        raise RuntimeError("The existing manifest has no publication evidence.")
    publisher = db.scalar(
        select(User).where(User.username == publisher_login.get("username"))
    )
    if publisher is None:
        raise RuntimeError("The synthetic publisher is unavailable.")
    actual_releases = list(
        db.scalars(
            select(DataProductRelease).where(
                DataProductRelease.data_product_id.in_(list(products.values()))
            )
        )
    )
    if {release.id for release in actual_releases} != set(release_ids.values()):
        raise RuntimeError(
            "Manifested immutable release history changed; review it before rerunning."
        )
    versions = manifest.get("current_versions")
    if not isinstance(versions, dict):
        raise RuntimeError("The manifest has no verified current versions.")
    # Older walkthroughs with direct column memberships require review, never silent reuse or immutable rewrites.
    non_table_membership = db.scalar(
        select(DataProductAsset.id)
        .join(Asset, Asset.id == DataProductAsset.asset_id)
        .where(
            DataProductAsset.data_product_id.in_(list(products.values())),
            ~Asset.asset_type.has(code="table"),
        )
        .limit(1)
    )
    if non_table_membership is not None:
        raise RuntimeError(
            "Manifested Products contain non-table Asset memberships; choose a new manifest path for table-only fixtures."
        )
    for key, identity in products.items():
        product = db.get(DataProduct, identity)
        if product is None or product.current_published_version != versions.get(key):
            raise RuntimeError(
                "Manifested current publication changed; review it before rerunning."
            )
        release = product.current_published_release
        if key == "unpublished":
            if product.status != "build" or release is not None:
                raise RuntimeError(
                    "The unpublished example acquired a formal publication."
                )
            continue
        if product.status != "published" or release is None:
            raise RuntimeError("A Published fixture has no valid current release.")
        publishing.validate_publication(
            PublicationRequest(
                declaration=release.original_submitted_yaml or release.declaration,
                data_product_id=product.id,
            ),
            db,
            publisher,
        )


def asset_pair(
    db: Session,
    creator: User,
    prefix: str,
    label: str,
    table_type: AssetType,
    column_type: AssetType,
    contains: AssetRelationshipType,
    source_id: int,
    source_code: str,
) -> tuple[Asset, Asset]:
    # Tables and columns are explicit catalog records with known required publication evidence, never inferred outputs.
    qualified_name = f"mysql://{source_code}/{prefix}/{label}"
    table = asset_service.create_asset(
        AssetCreate(
            asset_type_id=table_type.id,
            source_system_id=source_id,
            name=label,
            display_name=label.replace("_", " ").title(),
            description="Synthetic governed portfolio catalog data",
            external_qualified_name=qualified_name,
            metadata_json={
                "primary_key": None,
                "foreign_keys": [],
                "indexes": [],
                "constraints": [],
            },
        ),
        db,
        creator,
    )
    column = asset_service.create_asset(
        AssetCreate(
            asset_type_id=column_type.id,
            source_system_id=source_id,
            name="application_id",
            display_name="Application ID",
            external_qualified_name=qualified_name + "/application_id",
            metadata_json={
                "native_type": "decimal(10,2)",
                "nullable": False,
                "precision": 10,
                "scale": 2,
                "constraints": [],
            },
        ),
        db,
        creator,
    )
    relationship_service.create_relationship(
        AssetRelationshipCreate(
            relationship_type_id=contains.id,
            source_asset_id=table.id,
            target_asset_id=column.id,
        ),
        db,
        creator,
    )
    return table, column


def acknowledge(db: Session, owner: User, product_id: int) -> None:
    # Synthetic accounts exercise the ownership workflow; this is not a real human approval.
    product_service.acknowledge_ownership(
        product_id,
        DataProductOwnershipAcknowledgement(
            motivation="Synthetic seed execution exercising ownership acknowledgement; no human approval occurred.",
        ),
        db,
        owner,
    )


def ui_release(
    db: Session,
    publisher: User,
    product: DataProduct,
    version: str,
    *,
    purpose: str | None = None,
    exposed_asset_ids: list[int] | None = None,
) -> ReleaseResponse:
    # UI releases use the same confirmed revision-bound preview as real browser requests.
    request = UiPublicationRequest(
        version=version,
        expected_current_version=product.current_published_version,
        purpose=purpose,
        exposed_asset_ids=exposed_asset_ids,
    )
    plan = publishing.validate_ui_publication(product.id, request, db, publisher)
    return publishing.publish_ui(
        product.id,
        request.model_copy(
            update={"confirmed": True, "expected_revision": plan.expected_revision}
        ),
        db,
        publisher,
    )


def seed(db: Session, database: str) -> dict[str, JsonValue]:
    # Unique synthetic accounts and identities let repeated walkthroughs coexist without deleting existing records.
    prefix = "publication-ui-" + uuid4().hex[:10]
    logins: dict[str, JsonValue] = {}
    actors: list[User] = []
    for suffix, first, last, role in (
        ("creator", "Samira", "Steward", "admin"),
        ("publisher", "Erin", "Engineer", "admin"),
        ("owner", "Olivia", "Owner", "guest"),
        ("reader", "Casey", "Consumer", "guest"),
    ):
        password = secrets.token_urlsafe(24)
        user = User(
            username=f"{prefix}-{suffix}",
            firstname=first,
            lastname=last,
            email=f"{prefix}-{suffix}@example.test",
            password=hash_password(password),
            role=role,
        )
        logins[suffix] = {"username": user.username, "password": password}
        db.add(user)
        actors.append(user)
    db.flush()
    creator, publisher, owner, reader = actors
    domain = create_domain(
        DomainWrite(
            name=f"Application Platform {prefix}",
            description="Synthetic publication walkthrough domain",
            functional_owner_id=creator.id,
        ),
        db,
        creator,
    )
    # Explicit synthetic source identity supports the consumer Contract without invented connection settings.
    source = create_source_system(
        SourceSystemCreate(
            code=prefix.replace("-", "_"),
            name=f"Synthetic portfolio source {prefix}",
            source_type="mysql",
            environment="test",
            data_domain_id=domain.id,
            application_owner_id=creator.id,
        ),
        db,
        creator,
    )
    table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
    column_type = db.scalar(select(AssetType).where(AssetType.code == "column"))
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    if table_type is None or column_type is None or contains is None:
        raise RuntimeError(
            "Apply the reviewed catalog migrations before preparing publication fixtures."
        )
    table, column = asset_pair(
        db,
        creator,
        prefix,
        "application_portfolio",
        table_type,
        column_type,
        contains,
        source.id,
        source.code,
    )
    steward = product_service.create_data_product(
        DataProductWrite(
            name="Application Platform Portfolio",
            definition="Synthetic trusted application portfolio data for engineering and governance.",
            type="subject-oriented",
            update_frequency="daily",
            domain_id=domain.id,
            data_product_owner_id=owner.id,
            certification_status=False,
            status="build",
        ),
        db,
        creator,
    )
    product_service.link_asset(steward.id, table.id, db, creator)
    acknowledge(db, owner, steward.id)
    initial = ui_release(db, publisher, steward, "1.0.0")
    patch = ui_release(
        db,
        publisher,
        steward,
        "1.0.1",
        purpose="Synthetic application portfolio with clarified stewardship responsibilities.",
    )
    extra = asset_service.create_asset(
        AssetCreate(
            asset_type_id=column_type.id,
            source_system_id=source.id,
            name="application_name",
            display_name="Application name",
            external_qualified_name=f"mysql://{source.code}/{prefix}/application_portfolio/application_name",
            metadata_json={
                "native_type": "varchar(100)",
                "nullable": True,
                "length": 100,
                "constraints": [],
            },
        ),
        db,
        creator,
    )
    relationship_service.create_relationship(
        AssetRelationshipCreate(
            relationship_type_id=contains.id,
            source_asset_id=table.id,
            target_asset_id=extra.id,
        ),
        db,
        creator,
    )
    # A minor release adds another table; columns remain physical children, never Product memberships.
    extra_table, _ = asset_pair(
        db,
        creator,
        prefix,
        "application_names",
        table_type,
        column_type,
        contains,
        source.id,
        source.code,
    )
    minor = ui_release(
        db,
        publisher,
        steward,
        "1.1.0",
        exposed_asset_ids=[table.id, extra_table.id],
    )
    case = create_use_case(
        UseCaseWrite(
            name=f"Portfolio governance review {prefix}",
            description="Synthetic portfolio review",
            business_objective="Improve portfolio decisions",
            type="offensive",
            domain_id=domain.id,
            use_case_owner_id=reader.id,
        ),
        db,
        creator,
    )
    activity = UseCaseActivity(
        use_case=case,
        name="Portfolio reporting",
        description="Review data for the portfolio report.",
    )
    db.add(activity)
    db.flush()
    contract = create_data_use_contract(
        DataUseContractCreate(
            use_case_activity_id=activity.id,
            data_product_ids=[steward.id],
            purpose="Synthetic portfolio reporting",
            justification="Governance walkthrough",
            start_date=date(2026, 1, 1),
        ),
        db,
        reader,
    )
    # Create the successor after the consumer relationship so preservation is exercised through the real workflow.
    proposal = UiPublicationRequest(
        version="2.0.0", new_major=True, exposed_asset_ids=[table.id]
    )
    plan = publishing.validate_ui_publication(steward.id, proposal, db, publisher)
    staged = publishing.create_ui_major_proposal(
        steward.id,
        proposal.model_copy(
            update={"confirmed": True, "expected_revision": plan.expected_revision}
        ),
        db,
        publisher,
    )
    successor = db.get(DataProduct, staged.id)
    assert successor is not None
    acknowledge(db, owner, successor.id)
    major = ui_release(db, publisher, successor, "2.0.0")
    engineering_table, engineering_column = asset_pair(
        db,
        creator,
        prefix,
        "engineering_inventory",
        table_type,
        column_type,
        contains,
        source.id,
        source.code,
    )
    unpublished = product_service.create_data_product(
        DataProductWrite(
            name="Unpublished Application Catalogue",
            definition="Synthetic working catalogue awaiting its first formal publication.",
            type="source-system aligned",
            update_frequency="daily",
            domain_id=domain.id,
            data_product_owner_id=owner.id,
            certification_status=False,
            status="build",
        ),
        db,
        creator,
    )
    # Reuse application generation as a preview only, then submit an independent family through the API path.
    generated = publishing.ui_declaration(
        unpublished.id,
        UiPublicationRequest(
            version="1.0.0",
            name="Engineering Application Inventory",
            purpose="Synthetic application inventory submitted through the API.",
            exposed_asset_ids=[engineering_table.id],
        ),
        db,
        publisher,
    )
    if not isinstance(generated.declaration, dict):
        raise RuntimeError("Application declaration generation returned no document.")
    document = generated.declaration
    document["id"] = str(uuid4())
    original_yaml = (
        "# Synthetic seed-generated programmatic ODPS declaration\r\n# Comments and CRLF must survive copy/download.\r\n"
        + yaml.safe_dump(document, sort_keys=False, allow_unicode=True).replace(
            "\n", "\r\n"
        )
    )
    draft = publishing.create_draft(
        PublishRequest(declaration=original_yaml, confirmed=True), db, publisher
    )
    engineering = db.get(DataProduct, draft.id)
    assert engineering is not None
    acknowledge(db, owner, engineering.id)
    engineering_release = publishing.publish(
        PublishRequest(
            declaration=original_yaml, data_product_id=engineering.id, confirmed=True
        ),
        db,
        publisher,
        channel="api",
        provenance=ReleaseProvenance(
            pipeline="scripts.prepare_product_publication_ui",
            run=prefix,
        ),
    )
    db.commit()
    return {
        "schema": database,
        "users": logins,
        "domain_id": domain.id,
        "source_system_id": source.id,
        "products": {
            "steward_v1": steward.id,
            "steward_v2": successor.id,
            "engineering": engineering.id,
            "unpublished": unpublished.id,
        },
        "assets": {
            "shared_table": table.id,
            "shared_column": column.id,
            "v1_only_column": extra.id,
            "v1_only_table": extra_table.id,
            "engineering_table": engineering_table.id,
            "engineering_column": engineering_column.id,
        },
        "releases": {
            "steward_initial": initial.id,
            "steward_patch": patch.id,
            "steward_minor": minor.id,
            "steward_major": major.id,
            "engineering_original": engineering_release.id,
        },
        "current_versions": {
            "steward_v1": minor.version,
            "steward_v2": major.version,
            "engineering": engineering_release.version,
            "unpublished": None,
        },
        "seed_provenance": {
            "script": "scripts.prepare_product_publication_ui",
            "execution": prefix,
            "note": "Synthetic accounts and service calls; no human approval or external pipeline run occurred.",
        },
        "original_yaml": original_yaml,
        "use_case_id": case.id,
        "use_case_activity_id": activity.id,
        "contract_id": contract.id,
        "forbidden_publish_user": "reader",
        "read_visibility_note": "Authenticated human Product reads are catalogue-wide; anonymous publication reads require sign-in.",
    }


def prepare(database: str, manifest: Path) -> dict[str, JsonValue]:
    # Validate all operator/file boundaries before opening the database or applying reviewed Alembic migrations.
    require_isolated_database(database)
    path = private_manifest_path(manifest)
    previous = read_manifest(path, database)
    config = Config(str(SERVER / "alembic.ini"))
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    with SessionLocal() as db:
        if previous is not None:
            verify_existing_manifest(db, previous)
            return previous
        result = seed(db, database)
    write_manifest(path, result)
    return result


def main() -> None:
    # Operators select both the isolated schema and private manifest; no login credentials are printed.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database",
        required=True,
        help="Explicit isolated PostgreSQL database; must match DB_NAME and end in _test.",
    )
    parser.add_argument(
        "--manifest",
        required=True,
        type=Path,
        help="Private JSON manifest, preferably in the ignored server/test-results directory.",
    )
    args = parser.parse_args()
    try:
        prepare(args.database, args.manifest)
    except (RuntimeError, ValueError, OSError, SQLAlchemyError, HTTPException):
        raise SystemExit(
            "Publication fixture preparation failed. Verify the isolated test database and private manifest; existing records were not deleted."
        ) from None
    print(
        "Synthetic publication fixtures verified. Credentials are stored only in the private chmod600 manifest."
    )


if __name__ == "__main__":
    main()
