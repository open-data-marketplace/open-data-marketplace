"""Seed two domain-aligned Data Products for each canonical Data Domain.

Run after the reference, Application Domain/DAP and DAP technical Asset seeds:

    uv run python -m scripts.seed_domain_data_products \
        --database-name marketplace --confirm
"""

from __future__ import annotations

import argparse
import json
import logging
from collections import Counter
from dataclasses import asdict, dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.application_domains.model import ApplicationDomain
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.audit.context import AuditContext, bind_audit_context
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.data_products import service as product_service
from app.data_products.model import DataProduct, DataProductAsset
from app.data_products.schemas import DataProductUpdate, DataProductWrite
from app.domains.model import Domain
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.product_seed_publication import verify_published_seed
from scripts.reference_catalog import COUNTRIES
from scripts.reference_domain_data_products import (
    PRODUCT_USE_CASES,
    PRODUCTS,
    PUBLISHED_PRODUCT_KEYS,
    SEED_MARKER,
    DomainProductDefinition,
)
from scripts.seed_application_domains_and_daps import (
    DEFINITIONS as DAP_DEFINITIONS,
)
from scripts.seed_application_domains_and_daps import (
    DEMO_MARKER as DAP_DEMO_MARKER,
)
from scripts.seed_dap_technical_assets import (
    DOMAIN_ASSETS,
)
from scripts.seed_dap_technical_assets import (
    SEED_METADATA_KEY as TECHNICAL_SEED_METADATA_KEY,
)
from scripts.seed_dap_technical_assets import (
    SEED_VERSION as TECHNICAL_SEED_VERSION,
)
from scripts.seed_data_products import REFERENCE_ASSET_KEY
from scripts.seed_reference_data import DOMAINS

logger = logging.getLogger(__name__)
CONTAINS_CODE = "contains"
ROLE_ORDER = {"data_domain_owner": 0, "lead_data_steward": 1, "steward": 2}


@dataclass(frozen=True)
class ProductDomainSummary:
    domain: str
    data_product: str
    owner: str
    technical_asset_count: int
    dap_source_system_code: str
    dap_source_system_name: str
    technical_assets: tuple[str, ...]


@dataclass(frozen=True)
class SeedResult:
    products_created: int
    asset_links_created: int
    cross_domain_violations: int
    summaries: tuple[ProductDomainSummary, ...]


@dataclass(frozen=True)
class DomainPrerequisites:
    domain: Domain
    source: SourceSystem
    eligible_owners: tuple[User, ...]
    tables: dict[str, Asset]


def _validate_definitions() -> None:
    """Keep the product plan exactly aligned with the canonical DAP table inventory."""
    domain_keys = {item.key for item in DOMAINS}
    dap_keys = {item.domain_key for item in DAP_DEFINITIONS}
    asset_definitions = {item.domain_key: item for item in DOMAIN_ASSETS}
    product_counts = Counter(item.domain_key for item in PRODUCTS)
    if (
        domain_keys != dap_keys
        or domain_keys != set(asset_definitions)
        or set(product_counts) != domain_keys
        or any(
            count != (3 if key in {c.key for c in COUNTRIES} else 2)
            for key, count in product_counts.items()
        )
        or len({item.key for item in PRODUCTS}) != len(PRODUCTS)
        or len({item.name for item in PRODUCTS}) != len(PRODUCTS)
    ):
        raise RuntimeError(
            "The domain Data Product plan must contain two unique products per original "
            "domain and three per country."
        )

    for domain_key, asset_definition in asset_definitions.items():
        domain_products = [item for item in PRODUCTS if item.domain_key == domain_key]
        declared_tables = {table.name for table in asset_definition.tables}
        assigned_tables = [
            table_name
            for product in domain_products
            for table_name in product.technical_tables
        ]
        if (
            len(assigned_tables) != len(set(assigned_tables))
            or set(assigned_tables) != declared_tables
            or any(
                not 3 <= len(product.technical_tables) <= 11
                for product in domain_products
            )
            or any(not product.description.strip() for product in domain_products)
            or any(
                frequency not in {"real-time", "hourly", "daily", "weekly", "monthly"}
                for frequency in (
                    product.update_frequency for product in domain_products
                )
            )
        ):
            raise RuntimeError(
                f"Products for {domain_key!r} must partition its declared technical "
                "tables into two distinct, described and useful compositions."
            )


def _resolve_prerequisites(db: Session) -> dict[str, DomainPrerequisites]:
    """Resolve existing domains, their DAPs, domain members and marked DAP tables."""
    dap_definitions = {item.domain_key: item for item in DAP_DEFINITIONS}
    asset_definitions = {item.domain_key: item for item in DOMAIN_ASSETS}
    resolved: dict[str, DomainPrerequisites] = {}
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == CONTAINS_CODE)
    )
    if contains is None or not contains.is_active:
        raise RuntimeError("The active Contains Asset relationship is required.")

    for domain_definition in DOMAINS:
        dap_definition = dap_definitions[domain_definition.key]
        domain_matches = list(
            db.scalars(select(Domain).where(Domain.name == domain_definition.name))
        )
        if len(domain_matches) != 1:
            raise RuntimeError(
                f"Expected exactly one existing Data Domain {domain_definition.name!r}; "
                f"found {len(domain_matches)}. Run scripts.seed_reference_data first."
            )
        domain = domain_matches[0]
        source_matches = list(
            db.scalars(
                select(SourceSystem).where(
                    SourceSystem.code == dap_definition.source_system_code
                )
            )
        )
        if len(source_matches) != 1:
            raise RuntimeError(
                f"Expected exactly one DAP Source System "
                f"{dap_definition.source_system_code!r}; found {len(source_matches)}. "
                "Run scripts.seed_application_domains_and_daps first."
            )
        source = source_matches[0]
        if (
            not source.is_active
            or source.name != dap_definition.source_system_name
            or source.source_type != "databricks_unity_catalog"
            or source.data_domain_id is not None
            or source.application_domain_id is None
            or DAP_DEMO_MARKER not in (source.description or "")
        ):
            raise RuntimeError(
                f"DAP {source.code!r} is not the expected active DAP for "
                f"Data Domain {domain.name!r}."
            )
        application_domain = db.scalar(
            select(ApplicationDomain).where(
                ApplicationDomain.name == dap_definition.application_domain_name
            )
        )
        if (
            application_domain is None
            or application_domain.name != dap_definition.application_domain_name
        ):
            raise RuntimeError(
                f"DAP {source.code!r} has no matching Application Domain."
            )

        responsibilities = list(
            db.scalars(
                select(UserDomainResponsibility)
                .join(User, User.id == UserDomainResponsibility.user_id)
                .where(UserDomainResponsibility.domain_id == domain.id)
            )
        )
        responsibility_by_user: dict[int, str] = {}
        for responsibility in responsibilities:
            current_role = responsibility_by_user.get(responsibility.user_id)
            if current_role is None or ROLE_ORDER.get(
                responsibility.role, 9
            ) < ROLE_ORDER.get(current_role, 9):
                responsibility_by_user[responsibility.user_id] = responsibility.role
        users = {
            user.id: user
            for user in db.scalars(
                select(User).where(
                    User.id.in_(responsibility_by_user),
                    User.is_disabled.is_(False),
                )
            )
        }
        eligible_owners = tuple(
            sorted(
                users.values(),
                key=lambda user: (
                    ROLE_ORDER.get(responsibility_by_user[user.id], 9),
                    user.username,
                    user.id,
                ),
            )
        )
        if not eligible_owners:
            raise RuntimeError(
                f"Data Domain {domain.name!r} has no enabled eligible Data Product "
                "owner. Run or repair scripts.seed_reference_data."
            )

        expected_table_names = {
            table.name for table in asset_definitions[domain_definition.key].tables
        }
        expected_tables = {
            table.name: table
            for table in asset_definitions[domain_definition.key].tables
        }
        source_assets = list(
            db.scalars(
                select(Asset)
                .where(Asset.source_system_id == source.id)
                .options(joinedload(Asset.asset_type))
                .order_by(Asset.id)
            )
        )
        seeded_assets = {
            asset.id: asset
            for asset in source_assets
            if (asset.metadata_json or {}).get(TECHNICAL_SEED_METADATA_KEY)
            == TECHNICAL_SEED_VERSION
            # Reference Products own a separate catalogue, outside this seed's declared 100-table plan.
            and (asset.metadata_json or {}).get(REFERENCE_ASSET_KEY) != "1"
            and (asset.external_qualified_name or "").split("/")[3:4]
            == [asset_definitions[domain_definition.key].catalog_name]
        }
        if not seeded_assets:
            raise RuntimeError(
                f"DAP {source.code!r} has no Assets from the technical demo seed. "
                "Run scripts.seed_dap_technical_assets first."
            )
        asset_ids = set(seeded_assets)
        # Resolve visibility once for this DAP's declared Assets, rather than rescan the whole
        # catalogue for each relationship endpoint as the demo grows within one transaction.
        eligible_assets = (
            select(Asset.id)
            .where(Asset.id.in_(asset_ids), Asset.scan_eligible.is_(True))
            .cte("eligible_seeded_product_assets")
            .prefix_with("MATERIALIZED")
        )
        parent_by_child: dict[int, int] = {}
        for relationship in db.scalars(
            select(AssetRelationship)
            .join(AssetRelationshipType)
            .where(
                AssetRelationshipType.code == CONTAINS_CODE,
                AssetRelationshipType.is_active.is_(True),
                AssetRelationship.source_asset_id.in_(select(eligible_assets.c.id)),
                AssetRelationship.target_asset_id.in_(select(eligible_assets.c.id)),
            )
            .execution_options(include_excluded_assets=True)
        ):
            if relationship.target_asset_id in parent_by_child:
                raise RuntimeError(
                    f"Seeded technical Asset {relationship.target_asset_id} has "
                    "multiple Contains parents."
                )
            parent_by_child[relationship.target_asset_id] = relationship.source_asset_id
        tables = [
            asset
            for asset in seeded_assets.values()
            if asset.asset_type.code == "table"
            and asset.status == "active"
            and asset.origin == "discovered"
        ]
        tables_by_name: dict[str, Asset] = {}
        for table in tables:
            if table.name in tables_by_name:
                raise RuntimeError(
                    f"DAP {source.code!r} has duplicate seeded table name "
                    f"{table.name!r}."
                )
            schema_id = parent_by_child.get(table.id)
            schema = seeded_assets.get(schema_id) if schema_id is not None else None
            table_definition = expected_tables.get(table.name)
            catalog_id = (
                parent_by_child.get(schema_id) if schema_id is not None else None
            )
            catalog = seeded_assets.get(catalog_id) if catalog_id is not None else None
            valid_catalog_hierarchy = (
                schema is not None
                and schema.asset_type.code == "schema"
                and table_definition is not None
                and schema.name
                == asset_definitions[domain_definition.key].schemas[
                    table_definition.schema_index
                ]
                and catalog is not None
                and catalog.asset_type.code == "catalog"
                and catalog.name
                == asset_definitions[domain_definition.key].catalog_name
                and catalog.id not in parent_by_child
            )
            if not valid_catalog_hierarchy:
                raise RuntimeError(
                    f"Seeded table Asset {table.id} {table.name!r} does not resolve "
                    "through Contains to its Unity Catalog and Schema."
                )
            tables_by_name[table.name] = table
        missing_tables = expected_table_names - tables_by_name.keys()
        unexpected_tables = tables_by_name.keys() - expected_table_names
        if missing_tables or unexpected_tables:
            raise RuntimeError(
                f"DAP {source.code!r} has an unexpected technical table inventory; "
                f"missing={sorted(missing_tables)}, "
                f"unexpected={sorted(unexpected_tables)}. "
                "Run scripts.seed_dap_technical_assets first."
            )
        resolved[domain_definition.key] = DomainPrerequisites(
            domain=domain,
            source=source,
            eligible_owners=eligible_owners,
            tables=tables_by_name,
        )
    return resolved


def _product_definition_text(definition: DomainProductDefinition) -> str:
    return f"{definition.description}\n\n{SEED_MARKER}"


def _existing_products(
    db: Session,
) -> dict[str, DataProduct]:
    """Resolve marked records by stable domain/name and reject unmarked collisions."""
    product_by_key: dict[str, DataProduct] = {}
    expected_names = {item.name for item in PRODUCTS}
    marked_products = list(
        db.scalars(
            select(DataProduct).where(DataProduct.definition.contains(SEED_MARKER))
        )
    )
    unexpected_names = {
        product.name
        for product in marked_products
        if product.name not in expected_names
    }
    if unexpected_names:
        raise RuntimeError(
            "Found marked domain Data Products outside the current seed plan: "
            + ", ".join(sorted(unexpected_names))
            + "; preserving them for review."
        )
    for definition in PRODUCTS:
        matches = list(
            db.scalars(select(DataProduct).where(DataProduct.name == definition.name))
        )
        if len(matches) > 1:
            raise RuntimeError(
                f"Multiple existing Data Products are named {definition.name!r}."
            )
        if not matches:
            continue
        product = matches[0]
        if SEED_MARKER not in product.definition:
            raise RuntimeError(
                f"Data Product {definition.name!r} already exists outside this "
                "demo seed; preserving the existing product."
            )
        product_by_key[definition.key] = product
    return product_by_key


def _cross_domain_violations(
    db: Session, products: list[DataProduct]
) -> tuple[str, ...]:
    """Resolve every linked Asset's Data Domain through its actual DAP Source System."""
    if not products:
        return ()
    products_by_id = {product.id: product for product in products}
    product_ids = set(products_by_id)
    domain_ids = {product.domain_id for product in products}
    rows = list(
        db.execute(
            select(DataProductAsset, Asset, SourceSystem)
            .join(Asset, Asset.id == DataProductAsset.asset_id)
            .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
            .where(DataProductAsset.data_product_id.in_(product_ids))
        )
    )
    domains = {
        domain.id: domain
        for domain in db.scalars(select(Domain).where(Domain.id.in_(domain_ids)))
    }
    source_domain_ids = {
        asset.effective_domain_id
        for _, asset, source in rows
        if asset.effective_domain_id is not None
    }
    domains.update(
        {
            domain.id: domain
            for domain in db.scalars(
                select(Domain).where(Domain.id.in_(source_domain_ids))
            )
        }
    )
    violations = []
    product_definition_by_name = {item.name: item for item in PRODUCTS}
    dap_code_by_domain = {
        item.domain_key: item.source_system_code for item in DAP_DEFINITIONS
    }
    for association, asset, source in rows:
        product = products_by_id[association.data_product_id]
        expected_domain = domains.get(product.domain_id)
        actual_domain_id = asset.effective_domain_id
        actual_domain = (
            domains.get(actual_domain_id) if actual_domain_id is not None else None
        )
        definition = product_definition_by_name.get(product.name)
        expected_dap_code = (
            dap_code_by_domain.get(definition.domain_key)
            if definition is not None
            else None
        )
        if (
            actual_domain_id != product.domain_id
            or source is None
            or expected_dap_code is None
            or source.code != expected_dap_code
            or asset.asset_type.code != "table"
            or asset.origin != "discovered"
            or asset.status != "active"
            or source is not None
            and not source.is_active
            or (asset.metadata_json or {}).get(TECHNICAL_SEED_METADATA_KEY)
            != TECHNICAL_SEED_VERSION
        ):
            violations.append(
                f"Product {product.id} {product.name!r} expects Data Domain "
                f"{expected_domain.name if expected_domain else '<missing>'!r} "
                f"(id={product.domain_id}); technical Asset {asset.id} "
                f"{asset.name!r} resolves through DAP "
                f"{source.code if source is not None else '<missing>'!r} to "
                f"Data Domain "
                f"{actual_domain.name if actual_domain else '<missing>'!r} "
                f"(id={actual_domain_id}); expected a marked discovered table."
            )
    return tuple(violations)


def _summaries(
    db: Session,
    definitions_by_key: dict[str, DomainProductDefinition],
    products_by_key: dict[str, DataProduct],
) -> tuple[ProductDomainSummary, ...]:
    """Build the final per-product report from persisted product and Asset records."""
    summaries = []
    for definition in PRODUCTS:
        product = products_by_key[definition.key]
        owner = db.get(User, product.data_product_owner_id)
        domain = db.get(Domain, product.domain_id)
        if owner is None or domain is None:
            raise RuntimeError(
                f"Data Product {product.id} has a missing owner or Data Domain."
            )
        associations = list(
            db.scalars(
                select(DataProductAsset)
                .where(DataProductAsset.data_product_id == product.id)
                .options(
                    joinedload(DataProductAsset.asset).joinedload(Asset.source_system)
                )
                .order_by(DataProductAsset.asset_id)
            )
        )
        assets = [association.asset for association in associations]
        source_systems = {asset.source_system_id for asset in assets}
        if len(source_systems) != 1:
            raise RuntimeError(
                f"Data Product {product.name!r} must link to exactly one DAP."
            )
        source = db.get(SourceSystem, next(iter(source_systems)))
        if source is None:
            raise RuntimeError(
                f"Data Product {product.name!r} has no DAP Source System."
            )
        expected_assets = set(definitions_by_key[definition.key].technical_tables)
        if {asset.name for asset in assets} != expected_assets:
            raise RuntimeError(
                f"Data Product {product.name!r} does not have its complete declared "
                "technical table composition."
            )
        summaries.append(
            ProductDomainSummary(
                domain=domain.name,
                data_product=product.name,
                owner=owner.username,
                technical_asset_count=len(assets),
                dap_source_system_code=source.code,
                dap_source_system_name=source.name,
                technical_assets=tuple(sorted(asset.name for asset in assets)),
            )
        )
    return tuple(summaries)


def seed(db: Session) -> SeedResult:
    """Create missing domain products and table links atomically without term links."""
    _validate_definitions()
    products_created = asset_links_created = 0
    with db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        prerequisites = _resolve_prerequisites(db)
        # Resolve explicit same-domain consumption before creating any Product or membership.
        consumption_rows = list(
            db.scalars(
                select(UseCase).where(
                    UseCase.domain_id.in_([p.domain.id for p in prerequisites.values()])
                )
            )
        )
        consumers: dict[str, tuple[UseCase, ...]] = {}
        for definition in PRODUCTS:
            selected: list[UseCase] = []
            for name in PRODUCT_USE_CASES[definition.key]:
                matches = [
                    case
                    for case in consumption_rows
                    if case.domain_id == prerequisites[definition.domain_key].domain.id
                    and case.name == name
                ]
                if len(matches) != 1:
                    raise RuntimeError(
                        f"Expected one same-domain Use Case {name!r} for {definition.key}; found {len(matches)}."
                    )
                selected.append(matches[0])
            consumers[definition.key] = tuple(selected)
        products_by_key = _existing_products(db)
        existing_by_id = {product.id: product for product in products_by_key.values()}
        existing_links = list(
            db.scalars(
                select(DataProductAsset).where(
                    DataProductAsset.data_product_id.in_(set(existing_by_id) or {-1})
                )
            )
        )
        links_by_product: dict[int, set[int]] = {}
        for association in existing_links:
            links_by_product.setdefault(association.data_product_id, set()).add(
                association.asset_id
            )

        desired_assets: dict[str, tuple[Asset, ...]] = {}
        desired_product_by_asset: dict[int, str] = {}
        for definition in PRODUCTS:
            requirement = prerequisites[definition.domain_key]
            desired = tuple(
                requirement.tables[name] for name in definition.technical_tables
            )
            desired_ids = {asset.id for asset in desired}
            existing_product = products_by_key.get(definition.key)
            if existing_product is not None:
                if existing_product.domain_id != requirement.domain.id:
                    raise RuntimeError(
                        f"Seeded Data Product {existing_product.name!r} belongs to "
                        f"Data Domain id={existing_product.domain_id}, expected "
                        f"{requirement.domain.name!r} (id={requirement.domain.id})."
                    )
                eligible_owner_ids = {owner.id for owner in requirement.eligible_owners}
                if existing_product.data_product_owner_id not in eligible_owner_ids:
                    raise RuntimeError(
                        f"Seeded Data Product {existing_product.name!r} has an owner "
                        f"who is not an enabled member of {requirement.domain.name!r}."
                    )
                unexpected = (
                    links_by_product.get(existing_product.id, set()) - desired_ids
                )
                if unexpected:
                    raise RuntimeError(
                        f"Seeded Data Product {existing_product.name!r} has "
                        f"unexpected linked Assets {sorted(unexpected)}; preserving "
                        "the existing composition for review."
                    )
            for asset in desired:
                previous_product = desired_product_by_asset.get(asset.id)
                if previous_product is not None:
                    raise RuntimeError(
                        f"Technical table Asset {asset.id} is assigned by both "
                        f"{previous_product!r} and {definition.key!r}."
                    )
                desired_product_by_asset[asset.id] = definition.key
            desired_assets[definition.key] = desired

        all_desired_asset_ids = set(desired_product_by_asset)
        existing_assignments: dict[int, set[int]] = {}
        for link in db.scalars(
            select(DataProductAsset).where(
                DataProductAsset.asset_id.in_(all_desired_asset_ids)
            )
        ):
            existing_assignments.setdefault(link.asset_id, set()).add(link.family_id)
        for asset_id, product_key in desired_product_by_asset.items():
            assigned_families = existing_assignments.get(asset_id)
            expected_product = products_by_key.get(product_key)
            if assigned_families and (
                expected_product is None
                or assigned_families != {expected_product.family_id}
            ):
                raise RuntimeError(
                    f"Technical table Asset {asset_id} for {product_key!r} is already "
                    "claimed by a different Product family; no assignments "
                    "were changed."
                )

        list(
            db.scalars(
                select(DataProduct)
                .where(DataProduct.id.in_(existing_by_id))
                .order_by(DataProduct.id)
                .with_for_update(of=DataProduct)
            )
        )
        from app.data_products.membership import lock_membership_assets

        lock_membership_assets(
            db,
            family_ids=sorted(
                {product.family_id for product in existing_by_id.values()}
            ),
            asset_ids=sorted(all_desired_asset_ids),
        )
        for domain_definition in DOMAINS:
            domain_key = domain_definition.key
            requirement = prerequisites[domain_key]
            domain_products = [
                definition
                for definition in PRODUCTS
                if definition.domain_key == domain_key
            ]
            for product_position, definition in enumerate(domain_products):
                product = products_by_key.get(definition.key)
                is_new = product is None
                if product is None:
                    # Keep ownership with the Owner/Lead pair; the activity phase disables a demo Steward.
                    owner = requirement.eligible_owners[
                        min(product_position, 1, len(requirement.eligible_owners) - 1)
                    ]
                    data = DataProductWrite(
                        name=definition.name,
                        definition=_product_definition_text(definition),
                        type="subject-oriented",
                        update_frequency=definition.update_frequency,
                        data_product_owner_id=owner.id,
                        domain_id=requirement.domain.id,
                        certification_status=False,
                        icon="database",
                        status=definition.initial_status,
                    )
                    product = product_service.create_data_product(
                        data, db, owner, commit=False, review_on_submit=False
                    )
                    products_by_key[definition.key] = product
                    products_created += 1
                owner = next(
                    owner
                    for owner in requirement.eligible_owners
                    if owner.id == product.data_product_owner_id
                )
                # Recorded consumption makes these operational outputs traceable to their actual demo purpose.
                for consumer in consumers[definition.key]:
                    product_service.link_use_case(
                        product.id, consumer.id, db, owner, commit=False
                    )
                if product.current_published_version is not None:
                    verify_published_seed(
                        product,
                        DataProductWrite(
                            name=definition.name,
                            definition=_product_definition_text(definition),
                            type="subject-oriented",
                            update_frequency=definition.update_frequency,
                            data_product_owner_id=owner.id,
                            domain_id=requirement.domain.id,
                            certification_status=False,
                            status="published",
                        ),
                        [asset.id for asset in desired_assets[definition.key]],
                        db,
                        owner,
                    )
                    continue
                for asset in desired_assets[definition.key]:
                    _, created = product_service.link_asset(
                        product.id, asset.id, db, owner, commit=False
                    )
                    asset_links_created += created
                if is_new and definition.key in PUBLISHED_PRODUCT_KEYS:
                    # Publish new examples only after their complete DAP outputs are linked.
                    db.flush()
                    product_service.update_data_product(
                        product.id,
                        DataProductUpdate(status="published"),
                        db,
                        owner,
                        commit=False,
                        review_on_submit=False,
                    )
        db.flush()
        seeded_products = list(
            db.scalars(
                select(DataProduct).where(
                    DataProduct.name.in_([item.name for item in PRODUCTS])
                )
            )
        )
        if len(seeded_products) != len(PRODUCTS):
            raise RuntimeError(
                f"Expected exactly {len(PRODUCTS)} domain Data Products after seeding; "
                f"found {len(seeded_products)}."
            )
        counts_by_domain_id = Counter(product.domain_id for product in seeded_products)
        expected_counts = Counter(
            prerequisites[definition.domain_key].domain.id for definition in PRODUCTS
        )
        if counts_by_domain_id != expected_counts:
            raise RuntimeError(
                "Persisted domain Data Product counts do not match the declared portfolios: "
                + ", ".join(
                    f"{requirement.domain.name}: expected {expected_counts[requirement.domain.id]}, "
                    f"found {counts_by_domain_id[requirement.domain.id]}"
                    for requirement in prerequisites.values()
                    if counts_by_domain_id[requirement.domain.id]
                    != expected_counts[requirement.domain.id]
                )
            )
        violations = _cross_domain_violations(db, seeded_products)
        if violations:
            raise RuntimeError(
                "Data Product technical-asset domain validation failed:\n"
                + "\n".join(violations)
            )
        products_by_key = {
            definition.key: next(
                product
                for product in seeded_products
                if product.name == definition.name
            )
            for definition in PRODUCTS
        }
        summaries = _summaries(
            db, {item.key: item for item in PRODUCTS}, products_by_key
        )
        for summary in summaries:
            logger.info(
                "Seeded Data Product domain=%s name=%s owner=%s assets=%s DAP=%s",
                summary.domain,
                summary.data_product,
                summary.owner,
                summary.technical_asset_count,
                summary.dap_source_system_code,
            )
    return SeedResult(
        products_created=products_created,
        asset_links_created=asset_links_created,
        cross_domain_violations=0,
        summaries=summaries,
    )


def main() -> None:
    """Require explicit development-database acknowledgement before writing demo data."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-name",
        required=True,
        help="acknowledge the exact configured database",
    )
    parser.add_argument("--confirm", action="store_true", help="write the seed data")
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("Domain Data Product demo seed cannot run in production.")
    database_name = engine.url.database
    if not database_name or args.database_name != database_name:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    if not args.confirm:
        raise SystemExit(f"Would seed {database_name!r}. Re-run with --confirm.")
    with SessionLocal() as db:
        result = seed(db)
    print(
        json.dumps(
            {
                "products_created": result.products_created,
                "asset_links_created": result.asset_links_created,
                "cross_domain_violations": result.cross_domain_violations,
                "products": [asdict(summary) for summary in result.summaries],
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
