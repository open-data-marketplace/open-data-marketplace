"""Scan the configured demo source, then atomically seed product compositions."""

import logging
import re
from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.database import model_registry  # noqa: F401

# isort: split
from fastapi import HTTPException

from app.assets.default_metamodel import seed_default_metamodel
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.audit.context import AuditContext, bind_audit_context
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import SessionLocal
from app.data_products import service as product_service
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
)
from app.data_products.schemas import DataProductUpdate, DataProductWrite
from app.data_products.status import DataProductStatus
from app.data_use_contracts.native_types import column_metadata
from app.data_use_contracts.physical_locations import resolve_location
from app.data_use_contracts.requested_scope import related
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.source_systems.execution_lock import source_execution_lock
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.source_systems.scan_logging import emit_scan, scan_identity
from app.source_systems.sync_service import SessionFactory, run_source_system_sync
from app.use_cases.model import UseCase
from app.users.model import User
from scripts.product_seed_publication import verify_published_seed
from scripts.progress import announce
from scripts.reference_catalog import CATALOG
from scripts.reference_data_products import DISCLAIMER, PRODUCTS, ProductDefinition
from scripts.seed_comments import BUSINESS_TYPES as COMMENT_BUSINESS_TYPES
from scripts.seed_comments import seed_comments
from scripts.seed_tags import BUSINESS_TYPES, seed_tags

logger = logging.getLogger(__name__)
SUPPORTED_TYPES = frozenset({"table"})
REFERENCE_ASSET_KEY = "marketplace_reference_product_asset"

if TYPE_CHECKING:
    from scripts.seed_dap_technical_assets import DomainAssetDefinition


def reference_asset_definitions() -> tuple["DomainAssetDefinition", ...]:
    """Give each reference Product distinct synthetic outputs in its own DAP."""
    from scripts.seed_dap_technical_assets import DOMAIN_ASSETS

    definitions = []
    for domain in DOMAIN_ASSETS:
        tables = []
        for product in PRODUCTS:
            if product.domain_key != domain.domain_key:
                continue
            # Reuse domain-specific field sets without claiming another Product's tables.
            offset = len(tables)
            for table in domain.tables[offset : offset + product.asset_count]:
                tables.append(
                    replace(
                        table,
                        name=f"reference_{product.key.split('.', 1)[1]}_{table.name}",
                        description=f"Synthetic output for {product.name}: {table.description}",
                    )
                )
        if not tables:
            continue
        definitions.append(
            replace(
                domain,
                catalog_name=f"{domain.catalog_name}_reference",
                schemas=(
                    f"{domain.domain_key}_reference_core",
                    f"{domain.domain_key}_reference_support",
                ),
                tables=tuple(tables),
                table_description_indices=tuple(range(len(tables))),
                table_owner_indices=tuple(range(len(tables))),
                # Smaller reference catalogues retain a sparse first table without exhausting documentation slots.
                column_description_rate=0.25,
            )
        )
    if sum(len(item.tables) for item in definitions) != sum(
        p.asset_count for p in PRODUCTS
    ):
        raise RuntimeError(
            "The domain inventory cannot supply the reference Product plan."
        )
    return tuple(definitions)


def prepare_domain_assets(db: Session) -> None:
    """Seed domain-owned synthetic outputs; real scanned Assets keep their source identity."""
    from app.assets.model import AssetType
    from scripts import seed_dap_technical_assets as technical
    from scripts.seed_application_domains_and_daps import seed as seed_daps

    seed_daps(db)
    with db.begin(), technical.retained_inventory(db):
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        resolved = technical._resolve_prerequisites(db)
        seed_default_metamodel(db.connection())
        asset_types = {item.code: item for item in db.scalars(select(AssetType))}
        contains = db.scalars(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == "contains"
            )
        ).one()
        for definition in reference_asset_definitions():
            domain, source, owners = resolved[definition.domain_key]
            technical._seed_domain(
                db,
                definition,
                domain,
                source,
                owners,
                asset_types,
                contains,
            )
            # Mark only this dedicated catalogue as reference-Product inventory.
            catalogue = technical._qualified_name(source.code, definition.catalog_name)
            for asset in db.scalars(
                select(Asset).where(Asset.source_system_id == source.id)
            ):
                if asset.external_qualified_name == catalogue or (
                    asset.external_qualified_name or ""
                ).startswith(catalogue + "/"):
                    from app.assets.history_service import stage_existing

                    stage_existing(db, asset, change_source="system")
                    asset.metadata_json = {
                        **(asset.metadata_json or {}),
                        REFERENCE_ASSET_KEY: "1",
                    }
        db.flush()
        from app.assets.history_service import finalize_history_unit

        finalize_history_unit(db)


def asset_in_domain(asset: Asset, domain_id: int) -> bool:
    """Unknown or different Source System governance never qualifies as same-domain ownership."""
    source = asset.source_system
    return (
        source is not None
        and source.is_active
        and asset.effective_domain_id == domain_id
    )


@dataclass(frozen=True)
class Allocation:
    product_key: str
    asset_id: int
    asset_name: str
    asset_type: str
    reason: str


@dataclass(frozen=True)
class ProductSeedResult:
    products: int
    asset_links: int
    use_case_links: int
    business_term_links: int
    availability: tuple[tuple[str, int], ...]
    allocations: tuple[Allocation, ...]
    scan_run_id: int
    tags: int = 0
    tag_assignments: int = 0
    comments: int = 0
    comment_revisions: int = 0
    deleted_comments: int = 0


def refresh_source(
    source_code: str | None, factory: SessionFactory = SessionLocal
) -> tuple[str, int]:
    with factory() as db, db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        seed_default_metamodel(db.connection())
        statement = (
            select(SourceSystem)
            .join(SourceSystemConnection)
            .where(
                SourceSystem.is_active.is_(True),
                SourceSystemConnection.is_enabled.is_(True),
            )
            .with_for_update(of=(SourceSystem, SourceSystemConnection))
        )
        if source_code is not None:
            statement = statement.where(SourceSystem.code == source_code)
        sources = list(db.scalars(statement))
        if len(sources) != 1:
            raise RuntimeError(
                "Exactly one enabled demo source must be selected by stable code; "
                f"found {len(sources)}. Use --source-system-code."
            )
        source = sources[0]
        connection = source.connection
        if connection is None or not connection.credentials_configured:
            raise RuntimeError(f"Source {source.code!r} has no configured credentials.")
        code = source.code
        run = enqueue_source_sync(source, db)
        identity, run_id = scan_identity(run), run.id
    emit_scan("scan.queued", status="queued", **identity)

    # Discovery opens independent transactions; keep their scanner identity explicit too.
    def scanner_session() -> Session:
        db = factory()
        bind_audit_context(db, AuditContext.for_system("source-system-scanner"))
        return db

    result = run_source_system_sync(run_id, session_factory=scanner_session)
    if result.status != "succeeded":
        raise RuntimeError(
            f"Source {code!r} scan {run_id} did not succeed "
            f"({result.status}; {result.error_code or 'incomplete discovery'}). "
            "No Data Product changes were made."
        )
    logger.info(
        "Demo source %s scan %s succeeded: %s discovered assets",
        code,
        run_id,
        result.assets_discovered,
    )
    return code, run_id


def _tokens(value: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", value.lower())
    return {
        word[:-1] if len(word) > 3 and word.endswith("s") else word for word in words
    }


def _keywords(definition: ProductDefinition) -> set[str]:
    stop = _tokens(
        "data product provides governed reusable information insights business "
        "support related demonstration and for the of to in a an"
    )
    return (
        _tokens(
            " ".join(
                (
                    definition.name,
                    definition.description,
                    *definition.use_cases,
                    *definition.terms,
                    *definition.keywords,
                )
            )
        )
        - stop
    )


def _rank(
    asset: Asset, keywords: set[str], contexts: dict[int, str]
) -> tuple[int, int, str, int]:
    semantic = len(
        keywords
        & _tokens(
            " ".join(
                value
                for value in (asset.name, asset.display_name, asset.description)
                if value
            )
        )
    )
    context = len(
        keywords
        & _tokens(f"{asset.external_qualified_name or ''} {contexts.get(asset.id, '')}")
    )
    return (
        -semantic,
        -context,
        asset.external_qualified_name or asset.external_id or asset.name,
        asset.id,
    )


def _one[T](items: list[T], description: str) -> T:
    if len(items) != 1:
        raise RuntimeError(f"Expected exactly one {description}; found {len(items)}.")
    return items[0]


def _odcs_compatible_output(db: Session, table: Asset) -> bool:
    # New Published fixtures must expose real tables that the existing consumer-contract generator can describe.
    if table.source_system is None:
        return False
    try:
        resolve_location(table, table.source_system)
        children = list(
            db.scalars(select(Asset).where(Asset.id.in_(related(db, {table.id}))))
        )
        if not children or any(child.asset_type.code != "column" for child in children):
            return False
        for child in children:
            column_metadata(db, child)
            resolve_location(child, table.source_system)
    except HTTPException:
        # Unsupported inventory remains available to working examples; never guess a logical type.
        return False
    return True


def _seed_products(
    db: Session,
    source: SourceSystem,
    run_id: int,
    *,
    require_odcs_outputs: bool = False,
) -> ProductSeedResult:
    run = db.get(SourceSystemSyncRun, run_id)
    if (
        run is None
        or run.source_system_id != source.id
        or run.status != "succeeded"
        or run.started_at is None
    ):
        raise RuntimeError(
            "A completed successful scan of the selected source is required."
        )
    if not source.is_active:
        raise RuntimeError("Selected source is no longer active.")
    # Lock governance assignments before planning so a source cannot change domains mid-seed.
    list(
        db.scalars(
            select(SourceSystem)
            .order_by(SourceSystem.id)
            .with_for_update(of=SourceSystem)
            .execution_options(populate_existing=True)
        )
    )
    assets = list(
        db.scalars(
            select(Asset)
            .where(
                or_(
                    Asset.source_system_id == source.id,
                    Asset.metadata_json[REFERENCE_ASSET_KEY].as_string() == "1",
                )
            )
            .options(joinedload(Asset.asset_type), joinedload(Asset.source_system))
            .order_by(Asset.id)
        )
    )
    assignments: dict[int, set[int]] = {}
    families: dict[int, int] = {}
    for link in db.scalars(select(DataProductAsset)):
        if link.asset_id in families and families[link.asset_id] != link.family_id:
            raise RuntimeError(
                f"Asset {link.asset_id} has inconsistent cross-family memberships."
            )
        families[link.asset_id] = link.family_id
        assignments.setdefault(link.asset_id, set()).add(link.data_product_id)
    counts: Counter[str] = Counter(
        {
            "total_discovered": 0,
            "already_allocated": 0,
            "eligible_unallocated": 0,
            "unsupported": 0,
            "excluded": 0,
        }
    )
    eligible: dict[int, Asset] = {}
    for asset in assets:
        counts["total_discovered"] += 1
        if asset.id in assignments:
            counts["already_allocated"] += 1
        if asset.asset_type.code not in SUPPORTED_TYPES:
            counts["unsupported"] += 1
        elif (
            asset.status != "active"
            or not asset.asset_type.is_active
            or asset.origin != "discovered"
            or not asset.name.strip()
            or not (asset.external_qualified_name or asset.external_id)
            or asset.last_seen_at is None
            or asset.last_seen_at < run.started_at
        ):
            counts["excluded"] += 1
        else:
            eligible[asset.id] = asset
            if asset.id not in assignments:
                counts["eligible_unallocated"] += 1
    logger.info("Demo source asset availability: %s", dict(counts))
    parents = list(
        db.execute(
            select(AssetRelationship.target_asset_id, Asset.name)
            .join(Asset, Asset.id == AssetRelationship.source_asset_id)
            .join(AssetRelationshipType)
            .where(
                Asset.source_system_id == source.id,
                AssetRelationshipType.code == "contains",
                AssetRelationshipType.is_active.is_(True),
            )
            .order_by(AssetRelationship.id)
        )
    )
    contexts: dict[int, str] = {}
    for asset_id, name in parents:
        contexts[asset_id] = f"{contexts.get(asset_id, '')} {name}"

    # Resolve every reference and preserve existing compositions before any writes.
    from scripts.seed_reference_data import DOMAINS

    domain_names = {item.key: item.name for item in DOMAINS}
    products: dict[str, DataProduct | None] = {}
    owners: dict[str, User] = {}
    domains: dict[str, Domain] = {}
    cases: dict[str, list[UseCase]] = {}
    terms: dict[str, list[BusinessTerm]] = {}
    plan: list[Allocation] = []
    reserved = set(assignments)
    for position, definition in enumerate(PRODUCTS):
        key = definition.key
        announce(
            f"Reference / Data Product {position + 1}/{len(PRODUCTS)}: "
            f"{definition.name} (Asset, Use Case and Business Term links)"
        )
        domain = _one(
            list(
                db.scalars(
                    select(Domain).where(
                        Domain.name == domain_names[definition.domain_key]
                    )
                )
            ),
            f"seeded domain for {key}",
        )
        owner = db.get(User, domain.functional_owner_id)
        if owner is None or owner.is_disabled:
            raise RuntimeError(f"Seeded domain owner is unavailable for {key}.")
        domains[key], owners[key] = domain, owner
        matches = list(
            db.scalars(
                select(DataProduct).where(
                    DataProduct.domain_id == domain.id,
                    DataProduct.name == definition.name,
                )
            )
        )
        if len(matches) > 1:
            raise RuntimeError(f"Multiple Data Products named {definition.name!r}.")
        product = matches[0] if matches else None
        products[key] = product
        if product is not None and (
            product.data_product_owner_id != owner.id
            or DISCLAIMER not in product.definition
        ):
            raise RuntimeError(f"Conflicting manually maintained Data Product {key}.")
        # Preserved manual and historical Term links must obey the same boundary as new seed links.
        if product is not None:
            foreign_term_id = db.scalar(
                select(DataProductBusinessTerm.business_term_id)
                .join(
                    BusinessTerm,
                    BusinessTerm.id == DataProductBusinessTerm.business_term_id,
                )
                .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
                .where(
                    DataProductBusinessTerm.data_product_id == product.id,
                    Glossary.domain_id != domain.id,
                )
                .limit(1)
            )
            if foreign_term_id is not None:
                raise RuntimeError(
                    f"Data Product {key} has a Business Term outside its Data Domain: "
                    f"{foreign_term_id}."
                )
        cases[key] = [
            _one(
                list(
                    db.scalars(
                        select(UseCase).where(
                            UseCase.domain_id == domain.id, UseCase.name == name
                        )
                    )
                ),
                f"Use Case {name!r} for {key}",
            )
            for name in definition.use_cases
        ]
        # Reference Products keep their vocabulary when other Collections adopt namesakes.
        terms[key] = [
            _one(
                list(
                    db.scalars(
                        select(BusinessTerm)
                        .join(Glossary)
                        .where(
                            Glossary.domain_id == domain.id,
                            Glossary.name.in_(
                                item.name for item in CATALOG[definition.domain_key]
                            ),
                            BusinessTerm.name == name,
                            BusinessTerm.archived.is_(False),
                        )
                    )
                ),
                f"non-archived Business Term {name!r} for {key}",
            )
            for name in definition.terms
        ]
        existing_ids = [
            asset_id
            for asset_id, product_ids in assignments.items()
            if product is not None and product.id in product_ids
        ]
        if len(existing_ids) > definition.asset_count:
            raise RuntimeError(
                f"{key} has {len(existing_ids)} assets; expected {definition.asset_count}. "
                "Existing assignments were not removed."
            )
        for asset_id in existing_ids:
            if asset_id not in eligible:
                raise RuntimeError(
                    f"{key} has an ineligible or foreign-source asset {asset_id}."
                )
            asset = eligible[asset_id]
            if not asset_in_domain(asset, domain.id):
                raise RuntimeError(
                    f"{key} has Asset {asset_id} outside its Data Domain; "
                    "rebuild the development demo before rerunning. No memberships were changed."
                )
            if position < 6 and (
                asset.asset_type.code != "table" or not asset.external_qualified_name
            ):
                raise RuntimeError(
                    f"{key} requires explicit table outputs with Qualified Names."
                )
            plan.append(
                Allocation(
                    key, asset.id, asset.name, asset.asset_type.code, "preserved"
                )
            )
    required = sum(item.asset_count for item in PRODUCTS) - len(plan)
    available = counts["eligible_unallocated"]
    if available < required:
        raise RuntimeError(
            f"Insufficient eligible unallocated assets: required {required}, available {available}; "
            f"availability={dict(counts)}. No Data Product changes were made."
        )
    compatible_outputs: set[int] | None = None
    for position, definition in enumerate(PRODUCTS):
        remaining = definition.asset_count - sum(
            allocation.product_key == definition.key for allocation in plan
        )
        keywords = _keywords(definition)
        if (
            require_odcs_outputs
            and position < 6
            and remaining
            and compatible_outputs is None
        ):
            # Resolve capabilities once; later Product plans reuse the checked physical inventory.
            compatible_outputs = {
                asset.id
                for asset in eligible.values()
                if asset.asset_type.code == "table"
                and _odcs_compatible_output(db, asset)
            }
        candidates = sorted(
            (
                asset
                for asset in eligible.values()
                if asset.id not in reserved
                and asset_in_domain(asset, domains[definition.key].id)
                and (
                    position >= 6
                    or (
                        asset.asset_type.code == "table"
                        and asset.external_qualified_name
                        and (
                            not require_odcs_outputs
                            or asset.id in (compatible_outputs or set())
                        )
                    )
                )
            ),
            key=lambda asset: _rank(asset, keywords, contexts),
        )
        if len(candidates) < remaining:
            raise RuntimeError(
                f"{definition.key} has insufficient same-domain publication-eligible outputs; "
                "seed its domain-owned reference Assets and rerun. No Data Product changes were made."
            )
        for asset in candidates[:remaining]:
            reserved.add(asset.id)
            rank = _rank(asset, keywords, contexts)
            reason = (
                "semantic match"
                if rank[0] < 0
                else "schema/context match"
                if rank[1] < 0
                else "deterministic fallback"
            )
            plan.append(
                Allocation(
                    definition.key, asset.id, asset.name, asset.asset_type.code, reason
                )
            )
    expected = sum(item.asset_count for item in PRODUCTS)
    if (
        len(plan) != expected
        or len({item.asset_id for item in plan}) != expected
        or Counter(item.product_key for item in plan)
        != {item.key: item.asset_count for item in PRODUCTS}
    ):
        raise RuntimeError("The complete asset allocation plan failed validation.")

    created = asset_links = case_links = term_links = 0
    existing_products = [
        product for product in products.values() if product is not None
    ]
    list(
        db.scalars(
            select(DataProduct)
            .where(DataProduct.id.in_([product.id for product in existing_products]))
            .order_by(DataProduct.id)
            .with_for_update(of=DataProduct)
        )
    )
    from app.data_products.membership import lock_membership_assets

    lock_membership_assets(
        db,
        family_ids=sorted({product.family_id for product in existing_products}),
        asset_ids=sorted({allocation.asset_id for allocation in plan}),
    )
    for position, definition in enumerate(PRODUCTS):
        key = definition.key
        product = products[key]
        owner = owners[key]
        if product is not None and product.current_published_version is not None:
            verify_published_seed(
                product,
                DataProductWrite(
                    name=definition.name,
                    definition=f"{definition.description}\n\n{DISCLAIMER}",
                    type="subject-oriented",
                    update_frequency="daily",
                    data_product_owner_id=owner.id,
                    domain_id=domains[key].id,
                    certification_status=False,
                    status="published",
                ),
                [item.asset_id for item in plan if item.product_key == key],
                db,
                owner,
            )
        publication: DataProductWrite | None = None
        if product is None:
            status: DataProductStatus = (
                "published"
                if position < 6
                else "design"
                if position < 10
                else "build"
                if position < 13
                else "retired"
            )
            data = DataProductWrite(
                name=definition.name,
                definition=f"{definition.description}\n\n{DISCLAIMER}",
                type="subject-oriented",
                update_frequency="daily",
                data_product_owner_id=owner.id,
                domain_id=domains[key].id,
                certification_status=False,
                status=status,
            )
            # Published demo products must satisfy the same composition rules as authored products.
            if status == "published":
                publication = data
                data = data.model_copy(update={"status": "design"})
            product = product_service.create_data_product(
                data,
                db,
                owner,
                commit=False,
                review_on_submit=False,
            )
            created += 1
        for allocation in (item for item in plan if item.product_key == key):
            if (
                product.current_published_version is not None
                and allocation.reason == "preserved"
            ):
                continue
            _, added = product_service.link_asset(
                product.id, allocation.asset_id, db, owner, commit=False
            )
            asset_links += added
        if publication is not None:
            # Validate linked Assets and accepted ownership before publication, within the seed transaction.
            db.flush()
            product_service.update_data_product(
                product.id,
                DataProductUpdate.model_validate(publication.model_dump()),
                db,
                owner,
                commit=False,
                review_on_submit=False,
            )
        for case in cases[key]:
            _, added = product_service.link_use_case(
                product.id, case.id, db, owner, commit=False
            )
            case_links += added
        for term in terms[key]:
            existing = db.scalar(
                select(DataProductBusinessTerm).where(
                    DataProductBusinessTerm.data_product_id == product.id,
                    DataProductBusinessTerm.business_term_id == term.id,
                )
            )
            # Existing assertions survive demo account changes without new contributions.
            if existing is not None:
                if existing.state == "retired" or existing.pending_retirement:
                    logger.warning(
                        "Preserving retired/pending term link: %s term=%s", key, term.id
                    )
                continue
            actor = db.get(User, term.business_term_owner_id)
            if actor is None:
                raise RuntimeError(f"Business Term {term.id} has no owner.")
            _, added = product_service.link_business_term(
                product.id, term.id, db, actor, commit=False
            )
            term_links += added
    # Global classifications join the same atomic product phase after every referenced business entity exists.
    announce("Reference / Global Tags and business Tag assignments")
    tag_result = seed_tags(db, BUSINESS_TYPES)
    # Discussions share the Product transaction after every business target and reference user exists.
    announce("Reference / Business Comments and revision history")
    comment_result = seed_comments(db, COMMENT_BUSINESS_TYPES)
    db.flush()
    return ProductSeedResult(
        created,
        asset_links,
        case_links,
        term_links,
        tuple(counts.items()),
        tuple(plan),
        run_id,
        tags=tag_result.tags,
        tag_assignments=tag_result.assignments,
        comments=comment_result.comments,
        comment_revisions=comment_result.revisions,
        deleted_comments=comment_result.deleted,
    )


def seed_products(
    db: Session, source_code: str, run_id: int, *, require_odcs_outputs: bool = False
) -> ProductSeedResult:
    """Use an idle session; no product or link is committed until the whole plan succeeds."""
    with db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        source = db.scalar(
            select(SourceSystem)
            .where(SourceSystem.code == source_code)
            .with_for_update(of=SourceSystem)
        )
        if source is None:
            raise RuntimeError(f"Demo source {source_code!r} no longer exists.")
        with source_execution_lock(db, source.id) as require_owner:
            result = _seed_products(
                db, source, run_id, require_odcs_outputs=require_odcs_outputs
            )
            require_owner()
            return result


def run_data_product_phase(
    source_code: str | None = None,
    factory: SessionFactory = SessionLocal,
    *,
    scan_run_id: int | None = None,
    require_odcs_outputs: bool = False,
) -> ProductSeedResult:
    # Reuse the complete workflow bootstrap scan rather than scanning after reference writes.
    if scan_run_id is None:
        code, run_id = refresh_source(source_code, factory)
    else:
        if source_code is None:
            raise RuntimeError(
                "A stable source code is required to reuse a bootstrap scan."
            )
        code, run_id = source_code, scan_run_id
    with factory() as db:
        # Domain DAP registrations and their dedicated reference inventory precede allocation.
        prepare_domain_assets(db)
        if require_odcs_outputs:
            return seed_products(db, code, run_id, require_odcs_outputs=True)
        return seed_products(db, code, run_id)
