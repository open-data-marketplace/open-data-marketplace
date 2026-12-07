"""Deterministic scenario plans use real policy capabilities, not database ordering."""

from collections import Counter
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.assets.model import Asset, AssetType
from app.data_products.model import DataProduct, DataProductRelease
from app.data_use_contracts.models import DataUseContractRevision
from app.data_use_contracts.requested_scope import RequestedTable
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    ColumnPolicy,
    ScopeSnapshot,
)
from app.domains.model import Domain
from app.use_cases.model import UseCase
from app.users.model import User
from scripts import seed_data_use_contract_odcs as seeder
from scripts import seed_reference_data as reference
from scripts.reference_catalog import COUNTRIES


def candidate(index: int) -> seeder.Candidate:
    # Independently owned domains expose typed table/column shapes without a database dependency.
    owner = User(
        id=index,
        username=f"owner-{index}",
        email=f"owner-{index}@example.test",
        password="unused",
    )
    product = DataProduct(
        id=index,
        name=f"Product {index}",
        domain_id=index,
        environment="catalog",
        major_version=1,
        data_product_owner_id=index,
    )
    case = UseCase(
        id=index,
        name=f"Case {index}",
        domain_id=index,
        use_case_owner_id=index,
        status="active",
    )
    tables = []
    logical = {}
    for number in range(2):
        table_id = index * 100 + number * 10
        table = Asset(
            id=table_id,
            name=f"table_{number}",
            source_system_id=index,
            asset_type=AssetType(code="table", name="Table"),
            external_qualified_name=f"mysql://source_{index}/db/table_{number}",
        )
        columns = []
        for offset, kind in ((1, "integer"), (2, "string")):
            column = Asset(
                id=table_id + offset,
                name=f"attribute_{offset}",
                external_qualified_name=f"{table.external_qualified_name}/attribute_{offset}",
            )
            columns.append(column)
            logical[column.id] = kind
        tables.append(RequestedTable(index, table, tuple(columns)))
    return seeder.Candidate(
        product, owner, case, owner, tuple(tables), logical, f"Domain {index}"
    )


def test_stable_plan_and_independent_owners():
    # All required terminal states and policy examples have explicit ordered histories.
    plans = seeder.build_scenarios([candidate(1), candidate(2), candidate(3)])
    assert len(plans) == len({p.key for p in plans}) == 30
    assert sum(p.status == "approved" for p in plans) == 24
    assert sum(p.status == "proposed" for p in plans) == 4
    assert sum(p.status == "rejected" for p in plans) == 2
    assert {s.action for p in plans for s in p.steps} == {
        "approve",
        "reject",
        "exclude",
        "exclude_table",
        "mask",
        "filter",
        "include",
        "amend",
    }
    main = next(p for p in plans if p.key == "multi-independent")
    assert len({p.owner.id for p in main.products}) == 2
    assert main.steps[1].action == "approve" and main.steps[2].product_index == 1
    assert seeder.seed_key(main.key) == seeder.seed_key(main.key)
    assert seeder.seed_key(main.key) != seeder.seed_key(main.key, "event-1")
    assert seeder.request_data(main, 21).end_date == seeder.END_DATE


def test_country_contracts_do_not_reassign_original_receipts():
    # Alphabetically earlier country domains must not steal any original consumer scenario.
    original = [candidate(index) for index in range(1, 4)]
    countries = [
        replace(candidate(index), domain_name=country.name)
        for index, country in enumerate(COUNTRIES, 10)
    ]
    for selected, country in zip(countries, COUNTRIES, strict=True):
        selected.product.name = country.product_names[0]
        selected.product.status = "published"
    baseline = seeder.build_scenarios(original)
    plans = seeder.build_scenarios(
        sorted([*original, *countries], key=lambda c: c.domain_name)
    )
    assert plans[:30] == baseline
    assert len(plans) == 30 + 3 * len(COUNTRIES)
    for country in COUNTRIES:
        rows = [
            plan for plan in plans if plan.key.startswith(f"country-{country.key}-")
        ]
        assert Counter(plan.status for plan in rows) == {
            "approved": 1,
            "proposed": 1,
            "rejected": 1,
        }
        assert len({plan.purpose for plan in rows}) == 3
        assert all(plan.products[0].domain_name == country.name for plan in rows)
        assert all(plan.products[0].product.status == "published" for plan in rows)
        assert all(
            seeder.request_data(plan, 21).use_case_activity_id == 21 for plan in rows
        )


def test_incomplete_country_contract_inventory_is_not_silently_skipped():
    # Partial country eligibility must fail before any consumer request is written.
    country = replace(candidate(10), domain_name=COUNTRIES[0].name)
    with pytest.raises(RuntimeError, match="ODCS-eligible Published Product"):
        seeder.build_scenarios([candidate(1), candidate(2), country])


def test_expanded_catalogue_reuses_customer_and_leaves_unused_products():
    # New Published Products broaden usage, while Customer 360 demonstrates repeated consumption.
    candidates = [candidate(index) for index in range(1, 24)]
    customer = replace(candidates[5], domain_name="Customer")
    customer.product.name = "Customer 360 Profile"
    candidates[5] = customer
    plans = seeder.build_scenarios(candidates)
    usage = Counter(c.product.id for plan in plans for c in plan.products)
    assert usage[customer.product.id] >= 4
    assert 6 < len(usage) < len(candidates)
    original_ids = {c.product.id for plan in plans[:15] for c in plan.products}
    assert len(set(usage) - original_ids) >= 8
    assert plans == seeder.build_scenarios(candidates)


def test_customer_domain_fallback_reuses_existing_customer_data():
    # A reference-only catalogue still demonstrates Customer reuse without a new domain Product.
    customer = replace(candidate(2), domain_name="Customer")
    plans = seeder.build_scenarios([candidate(1), customer, candidate(3)])
    additions = plans[15:]
    assert sum(customer in plan.products for plan in additions) >= 4


@pytest.mark.parametrize(
    "candidates,match",
    [([], "No ODCS-eligible"), ([candidate(1)], "two independently owned")],
)
def test_insufficient_eligible_inventory_fails(candidates, match):
    # Missing prerequisites never cause implicit publication or ownership reassignment.
    with pytest.raises(RuntimeError, match=match):
        seeder.build_scenarios(candidates)


def test_masking_requires_actual_supported_metadata():
    # An otherwise usable inventory cannot manufacture a redact-compatible string property.
    candidates = [
        replace(c, logical_types={key: "integer" for key in c.logical_types})
        for c in [candidate(1), candidate(2)]
    ]
    with pytest.raises(RuntimeError, match="eligible string column"):
        seeder.build_scenarios(candidates)


def test_multi_owner_plan_prefers_another_source_when_available():
    # A later eligible source must not lose to an earlier same-source Product after selecting the maskable owner.
    first, same_source, other_source = candidate(1), candidate(2), candidate(3)
    for table in same_source.tables:
        table.table.source_system_id = first.tables[0].table.source_system_id
    scenario = next(
        p
        for p in seeder.build_scenarios([first, same_source, other_source])
        if p.key == "multi-independent"
    )
    assert scenario.products[1].product.id == other_source.product.id


@pytest.mark.parametrize(
    "missing,reason",
    [
        ("owner", "owner is missing"),
        ("release", "No current immutable published release"),
    ],
)
def test_published_label_does_not_replace_owner_or_release_evidence(missing, reason):
    # Legacy/incomplete catalogue projections must fail eligibility before discovery or a new request is attempted.
    selected = candidate(1)
    selected.product.status = "published"
    selected.product.current_published_version = "1.0.0"
    selected.product.ownership_acknowledged = True
    selected.product.current_published_release = (
        None
        if missing == "release"
        else DataProductRelease(
            validation_report={"valid": True}, declaration_yaml="stored artifact"
        )
    )
    db = MagicMock()
    db.scalars.side_effect = [[Domain(id=1, name="Domain 1")], [selected.product], []]
    db.get.return_value = None if missing == "owner" else selected.owner
    eligible, excluded = seeder.eligible_products(db)
    assert eligible == []
    assert reason in str(excluded[0]["reason"])


def test_include_restores_a_previously_excluded_column():
    # Projection changes in both directions retain every requested object.
    selected = candidate(1)
    scope = ScopeSnapshot(
        bindings_complete=True,
        policies=AccessPolicyDocument(
            target="source_system",
            columns=[
                ColumnPolicy(
                    data_product_id=1,
                    table_asset_id=t.table.id,
                    column_asset_id=c.id,
                    action="include",
                    reason="Requested",
                )
                for t in selected.tables
                for c in t.columns
            ],
        ),
    )
    row = DataUseContractRevision(
        id=1,
        data_use_contract_id=1,
        request_context={
            "revision_request": {"scope_snapshot": scope.model_dump(mode="json")}
        },
    )
    scenario = seeder.Scenario("include", "Review", (selected,), ())
    excluded, _ = seeder.policy_change(
        MagicMock(), scenario, row, seeder.Step(0, "exclude")
    )
    assert sum(c.action == "exclude" for c in excluded.columns) == 1
    scope.policies = excluded
    row.request_context = {
        "revision_request": {"scope_snapshot": scope.model_dump(mode="json")}
    }
    included, _ = seeder.policy_change(
        MagicMock(), scenario, row, seeder.Step(0, "include")
    )
    assert all(c.action == "include" for c in included.columns)


@pytest.mark.parametrize("defer", [False, True])
def test_odcs_seed_is_the_last_reference_phase(monkeypatch, defer):
    # The final phase follows even optional Data Issues; real-MySQL tests cover the complete pipeline.
    from scripts.seed_classifications import ClassificationSeedResult
    from scripts.seed_critical_data_elements import CDESeedResult
    from scripts.seed_data_products import ProductSeedResult

    events = []
    monkeypatch.setattr(
        "sys.argv",
        [
            "seed",
            "--development-database",
            "test",
            "--confirm",
            "--with-data-issues",
            *(["--defer-data-use-contracts"] if defer else []),
        ],
    )
    monkeypatch.setattr(
        reference, "engine", SimpleNamespace(url=SimpleNamespace(database="test"))
    )
    monkeypatch.setattr(reference, "application_environment", lambda: "DEVELOPMENT")
    for name in (
        "require_current_revision",
        "bootstrap_administrator",
        "bootstrap_source",
        "scan_local_source",
    ):
        monkeypatch.setattr(reference, name, lambda *args: 1)
    monkeypatch.setattr(reference, "SessionLocal", MagicMock())
    monkeypatch.setattr(reference, "seed", lambda db: reference.SeedResult())
    monkeypatch.setattr(reference, "seed_cdes", lambda *args: CDESeedResult())
    monkeypatch.setattr(
        reference,
        "run_data_product_phase",
        lambda *args, **kwargs: ProductSeedResult(0, 0, 0, 0, (), (), 1),
    )
    monkeypatch.setattr(
        "scripts.seed_classifications.seed_classifications",
        lambda *args: events.append("classifications") or ClassificationSeedResult(),
    )
    monkeypatch.setattr(
        "scripts.seed_data_issues.run_seed",
        lambda **kwargs: events.append("issues") or {},
    )
    monkeypatch.setattr(
        seeder, "run_seed", lambda **kwargs: events.append("contracts") or {}
    )
    reference.main()
    assert events == ["classifications", "issues", *([] if defer else ["contracts"])]


def test_seed_failures_are_not_suppressed(monkeypatch):
    # Public validation detail must produce a failing CLI status.
    monkeypatch.setattr(seeder, "require_current_revision", lambda: None)
    monkeypatch.setattr(
        "sys.argv", ["seed", "--development-database", "test", "--confirm"]
    )

    def rejected(**kwargs):
        # Deliberate public errors remain actionable without database tracebacks.
        raise HTTPException(422, "No eligible published metadata")

    monkeypatch.setattr(seeder, "run_seed", rejected)
    with pytest.raises(SystemExit, match="No eligible published metadata"):
        seeder.main()
