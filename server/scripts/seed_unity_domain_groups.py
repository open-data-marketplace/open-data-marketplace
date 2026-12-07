"""Offline retained inventory illustrating delegated exclusion and unresolved catalogs."""

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.history_model import AssetHistory
from app.assets.history_service import finalize_history_unit
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.audit.context import AuditContext, bind_audit_context
from app.connectors.models import DiscoveredAsset
from app.source_systems import filter_group_service, scan_service
from app.source_systems.filter_group_model import (
    FilterGroup,
    FilterGroupMember,
    FilterGroupPolicy,
)
from app.source_systems.filter_group_schemas import (
    GroupDraftInput,
    GroupInput,
    GroupMembersInput,
)
from app.source_systems.model import SourceSystem
from app.source_systems.scan_evaluator import evaluate
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.scan_schemas import FilterGroupPolicyInput, GroupFilterInput
from app.users.model import User
from scripts.reference_unity_domain_catalogs import (
    BANKING_QUARANTINE,
    DOMAIN_PREFIXES,
    SOURCE_CODE,
    rule_key,
)
from scripts.seed_bootstrap import ADMIN_USERNAME

# These are retained imported snapshots, not promises that excluded namespaces will be fetched by a new scan.
FIXTURE_CATALOGS = {
    "banking_payments": ("live", "test_integration", "scratch"),
    "banking_lending": ("live", "test_quality", "scratch"),
    "banking_sandbox": ("live",),
    BANKING_QUARANTINE: ("live",),
    "customer_services": ("live", "tmp_work", "attempts"),
    "finance_reporting": ("live", "test_extract"),
    "research_lab": ("live",),
    "external_exchange": ("live",),
    "unclassified_archive": ("live",),
}
UNMAPPED_CATALOGS = ("research_lab", "external_exchange", "unclassified_archive")


def _retained_state(
    db: Session, source_id: int
) -> dict[
    int,
    tuple[
        str | None, str | None, int | None, frozenset[tuple[int, int]], frozenset[int]
    ],
]:
    """Capture assignment, identity, containment and historical receipts before exclusion publication."""
    assets = list(
        db.scalars(
            select(Asset)
            .where(Asset.source_system_id == source_id)
            .execution_options(include_excluded_assets=True)
        )
    )
    ids = {asset.id for asset in assets}
    edges = list(
        db.scalars(
            select(AssetRelationship)
            .where(AssetRelationship.source_asset_id.in_(ids))
            .execution_options(include_excluded_assets=True)
        )
    )
    histories: dict[int, set[int]] = {identifier: set() for identifier in ids}
    for row in db.scalars(select(AssetHistory).where(AssetHistory.asset_id.in_(ids))):
        histories[row.asset_id].add(row.id)
    return {
        asset.id: (
            asset.external_id,
            asset.external_qualified_name,
            asset.effective_domain_id,
            frozenset(
                (edge.id, edge.target_asset_id)
                for edge in edges
                if edge.source_asset_id == asset.id
            ),
            frozenset(histories[asset.id]),
        )
        for asset in assets
    }


def seed(db: Session) -> None:
    """Import retained examples, then preview and publish exclusions through the application services."""
    from scripts import seed_dap_technical_assets as technical

    with db.begin(), technical.retained_inventory(db):
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        source = db.scalars(
            select(SourceSystem).where(SourceSystem.code == SOURCE_CODE)
        ).one()
        types = {item.code: item for item in db.scalars(select(AssetType))}
        contains = db.scalars(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == "contains"
            )
        ).one()
        by_name: dict[str, Asset] = {}
        db.info.pop("unity_demo_evaluation", None)
        for catalog, schemas in FIXTURE_CATALOGS.items():
            # All fixtures carry an explicit explanation of why retained excluded Assets are visible in storage.
            metadata = {
                "unity_domain_demo_retained": True,
                "fixture_note": "Previously imported offline snapshot retained when filters exclude scans",
            }
            observations: list[tuple[str, tuple[str, ...]]] = [("catalog", (catalog,))]
            for schema in schemas:
                observations.extend(
                    (kind, (catalog, schema, *suffix))
                    for kind, suffix in (
                        ("schema", ()),
                        ("table", ("events",)),
                        ("column", ("events", "event_id")),
                        ("column", ("events", "event_status")),
                    )
                )
            declared: list[tuple[DiscoveredAsset, Asset]] = []
            for kind, path in observations:
                item = technical._discovered_asset(
                    source,
                    kind,
                    path,
                    name=path[-1],
                    description="Retained imported delegation rehearsal fixture",
                    parent=path[:-1] if len(path) > 1 else None,
                    metadata=metadata,
                    attributes={
                        "data_type": "string",
                        "native_type": "STRING",
                        "nullable": False,
                    }
                    if kind == "column"
                    else None,
                )
                asset, _, _ = technical._persist_discovered_asset(
                    db, source, types, item, by_name, contains
                )
                declared.append((item, asset))
            technical._record_declared_inventory(
                db,
                source,
                technical._qualified_name(SOURCE_CODE, catalog),
                declared,
                by_name,
                contains,
                publication_evidence=False,
            )
        db.flush()
        finalize_history_unit(db)
        admin = db.scalars(select(User).where(User.username == ADMIN_USERNAME)).one()
    plans = {
        "bank": [
            GroupFilterInput(
                name="Exclude sandbox catalog",
                kind="catalog",
                pattern="banking_sandbox",
            ),
            GroupFilterInput(
                name="Exclude test schemas",
                kind="schema",
                match="glob",
                pattern="test_*",
            ),
            GroupFilterInput(
                name="Exclude payments scratch",
                kind="schema",
                pattern="scratch",
                parent_identity=technical._qualified_name(
                    SOURCE_CODE, "banking_payments"
                ),
            ),
        ],
        # New filters use the supported Glob prefix while retaining the temporary-schema boundary.
        "customer": [
            GroupFilterInput(
                name="Exclude temporary schemas",
                kind="schema",
                match="glob",
                pattern="tmp_*",
            )
        ],
        "finance": [
            GroupFilterInput(
                name="Exclude finance test schemas",
                kind="schema",
                match="glob",
                pattern="test_*",
            )
        ],
    }
    shared_editor_id: int | None = None
    for domain_key, rules in plans.items():
        # Unity Catalog groups now follow Data Domain ownership across every included catalog rule.
        resolved = technical._resolve_prerequisites(db)
        domain = resolved[domain_key][0]
        group = db.scalar(
            select(FilterGroup).where(
                FilterGroup.source_system_id == source.id,
                FilterGroup.domain_id == domain.id,
                FilterGroup.deleted_at.is_(None),
            )
        )
        if group is None:
            read = filter_group_service.manage_group(
                db,
                admin,
                source.id,
                GroupInput(
                    name={
                        "bank": "Banking catalogs",
                        "customer": "Customer catalogs",
                        "finance": "Finance catalogs",
                    }[domain_key],
                    domain_id=domain.id,
                    description="Explicit demo editors manage exclusions within the published inclusion.",
                ),
            )
            group = db.get(FilterGroup, read.id)
            assert group is not None
        # Existing domain members supply explicit authorization; Application Domain custody is independent.
        editors = resolved[domain_key][2][:2]
        if len(editors) != 2:
            raise RuntimeError(
                f"Two enabled demo editors are required for {domain_key}"
            )
        members = [person.id for person in editors]
        editor = editors[0]
        # One existing demo editor has two explicit grants, independently of domain responsibilities.
        if domain_key == "bank":
            shared_editor_id = editor.id
        elif domain_key == "finance" and shared_editor_id not in members:
            assert shared_editor_id is not None
            members.append(shared_editor_id)
        current_members = set(
            db.scalars(
                select(FilterGroupMember.user_id).where(
                    FilterGroupMember.group_id == group.id
                )
            )
        )
        if current_members != set(members):
            filter_group_service.set_members(
                db,
                admin,
                source.id,
                group.id,
                GroupMembersInput(revision=group.revision, user_ids=members),
            )
        settings = FilterGroupPolicyInput(scope_rules=rules)
        active = (
            db.get(FilterGroupPolicy, group.active_policy_id)
            if group.active_policy_id
            else None
        )
        # Freeze retained identity and any existing history immediately before publication.
        # Initial import records an inventory receipt; Asset History starts with later changes.
        before = _retained_state(db, source.id)
        if active is None:
            fixture = {
                "bank": ("banking_sandbox", "live"),
                "customer": ("customer_services", "tmp_work"),
                "finance": ("finance_reporting", "test_extract"),
            }[domain_key]
            identity = technical._qualified_name(SOURCE_CODE, *fixture, "events")
            retained = next(
                (identifier, state)
                for identifier, state in before.items()
                if state[1] == identity
            )
            asset = db.get(Asset, retained[0])
            if asset is None or not asset.scan_eligible:
                raise RuntimeError(
                    f"Retained fixture must be eligible before delegated publication: {identity}"
                )
        if (
            active is None
            or FilterGroupPolicyInput.model_validate(active.settings) != settings
        ):
            draft = filter_group_service.save_policy(
                db, editor, source.id, group.id, GroupDraftInput(settings=settings)
            )
            preview = filter_group_service.preview(
                db, editor, source.id, group.id, draft.id
            )
            filter_group_service.publish(
                db, editor, source.id, group.id, draft.id, preview.token
            )
        db.commit()
        after = _retained_state(db, source.id)
        for identifier, original in before.items():
            current = after.get(identifier)
            if (
                current is None
                or current[:4] != original[:4]
                or not original[4].issubset(current[4])
            ):
                raise RuntimeError(
                    f"Delegated publication changed retained identity, domain, containment or history: {identifier}"
                )
        db.commit()
    verify(db)
    db.commit()


def verify(db: Session) -> dict[str, int]:
    """Fail the complete seed if an offline fixture differs from real policy evaluation."""
    from app.domains.model import Domain
    from scripts.seed_dap_technical_assets import DOMAIN_ASSETS, _qualified_name
    from scripts.seed_reference_data import DOMAINS

    source = db.scalars(
        select(SourceSystem).where(SourceSystem.code == SOURCE_CODE)
    ).one()
    if (
        db.scalar(
            select(SourceSystem.id).where(
                SourceSystem.code.like("dap\\_%", escape="\\")
            )
        )
        is not None
    ):
        raise RuntimeError("Retired per-domain DAP sources were recreated")
    assets = list(
        db.scalars(
            select(Asset)
            .where(Asset.source_system_id == source.id)
            .execution_options(include_excluded_assets=True)
        )
    )
    names = {asset.external_qualified_name: asset for asset in assets}
    # The scope and review screens read discovery receipts, including retained excluded namespaces.
    receipts = list(
        db.scalars(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == source.id
            )
        )
    )
    if len(receipts) != len(assets) or {row.imported_asset_id for row in receipts} != {
        asset.id for asset in assets
    }:
        raise RuntimeError(
            "Every imported fixture must retain its source discovery inventory receipt"
        )
    domains = {item.name: item.id for item in db.scalars(select(Domain))}
    policy = filter_group_service.evaluation(db, source)
    for definition in DOMAIN_ASSETS:
        domain = next(item for item in DOMAINS if item.key == definition.domain_key)
        asset = names[_qualified_name(SOURCE_CODE, definition.catalog_name)]
        if asset.effective_domain_id != domains[domain.name] or not asset.scan_eligible:
            raise RuntimeError(f"Domain inclusion failed for {domain.name}")
    cases = {
        ("banking_payments", "live"): True,
        ("banking_payments", "test_integration"): False,
        ("banking_lending", "test_quality"): False,
        ("banking_payments", "scratch"): False,
        ("banking_lending", "scratch"): True,
        ("banking_sandbox", "live"): False,
        (BANKING_QUARANTINE, "live"): False,
        ("customer_services", "tmp_work"): False,
        ("customer_services", "attempts"): True,
        ("finance_reporting", "live"): True,
        ("finance_reporting", "test_extract"): False,
        **{(name, "live"): False for name in UNMAPPED_CATALOGS},
    }
    for path, eligible in cases.items():
        for suffix, kind in (
            ((), "schema"),
            (("events",), "table"),
            (("events", "event_id"), "column"),
            (("events", "event_status"), "column"),
        ):
            identity = _qualified_name(SOURCE_CODE, *path, *suffix)
            asset = names[identity]
            decision = evaluate(
                policy,
                scan_service.chain_for_name(source, identity, kind),
                source.data_domain_id,
            )
            expected_domain = (
                None
                if path[0] in (*UNMAPPED_CATALOGS, BANKING_QUARANTINE)
                else domains[
                    "Customer"
                    if path[0].startswith("customer_")
                    else "Finance"
                    if path[0].startswith("finance_")
                    else "Banking"
                ]
            )
            if (
                asset.scan_eligible != eligible
                or decision.eligible != eligible
                or asset.effective_domain_id != expected_domain
                or decision.domain_id != expected_domain
            ):
                raise RuntimeError(
                    f"Persisted policy decision mismatch for {identity}: {decision}"
                )
    # Published links and explicit members are part of the fixture contract, not merely UI labels.
    inclusion_keys = {
        rule.logical_key
        for rule in policy.settings.scope_rules
        if rule.action == "include"
    }
    exclusions = [
        rule for rule in policy.settings.scope_rules if rule.action == "exclude"
    ]
    if inclusion_keys != {rule_key(key) for key in DOMAIN_PREFIXES} or [
        (rule.match, rule.pattern) for rule in exclusions
    ] != [("exact", BANKING_QUARANTINE)]:
        raise RuntimeError(
            "Expected eighteen logical inclusions and one mandatory source exclusion"
        )
    groups = list(
        db.scalars(
            select(FilterGroup).where(
                FilterGroup.source_system_id == source.id,
                FilterGroup.deleted_at.is_(None),
            )
        )
    )
    if {group.domain_id for group in groups} != {
        domains[name] for name in ("Banking", "Customer", "Finance")
    } or any(group.source_rule_key is not None for group in groups):
        raise RuntimeError(
            "Delegated groups must connect exactly once to their mapped Data Domains"
        )
    exclusion_count = 0
    for group in groups:
        published = db.get(FilterGroupPolicy, group.active_policy_id)
        members = set(
            db.scalars(
                select(FilterGroupMember.user_id).where(
                    FilterGroupMember.group_id == group.id
                )
            )
        )
        if (
            published is None
            or published.status != "published"
            or len(members) != (3 if group.domain_id == domains["Finance"] else 2)
            or published.author_id not in members
        ):
            raise RuntimeError(
                "Delegated exclusions must be published by an explicitly authorized demo editor"
            )
        exclusion_count += len(
            FilterGroupPolicyInput.model_validate(published.settings).scope_rules
        )
    for catalog in FIXTURE_CATALOGS:
        identity = _qualified_name(SOURCE_CODE, catalog)
        asset = names[identity]
        decision = evaluate(
            policy,
            scan_service.chain_for_name(source, identity, "catalog"),
            source.data_domain_id,
        )
        if catalog in UNMAPPED_CATALOGS:
            if (
                decision.eligible
                or not decision.pending
                or decision.domain_id is not None
                or asset.effective_domain_id is not None
                or asset.scan_eligible
            ):
                raise RuntimeError(f"Unmapped catalog unexpectedly admitted: {catalog}")
        elif catalog == BANKING_QUARANTINE and (
            decision.eligible or not decision.platform_locked
        ):
            raise RuntimeError(
                "The mandatory source exclusion must remain authoritative in the Banking group"
            )
    counts = Counter(asset.asset_type.code for asset in assets)
    counts["inventory_receipts"] = len(receipts)
    counts["filter_groups"] = len(groups)
    counts["logical_source_rules"] = 19
    counts["delegated_exclusions"] = exclusion_count

    counts["unmapped_catalogs"] = len(UNMAPPED_CATALOGS)
    print(f"Verified {SOURCE_CODE}: {dict(counts)}")
    return dict(counts)
