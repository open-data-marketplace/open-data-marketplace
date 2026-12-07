"""Publication handovers disclose inherited transfers and preserved ownership exceptions."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.assets.model import Asset, AssetType
from app.source_systems import filter_group_service, scan_review
from app.source_systems.model import SourceSystem
from app.source_systems.scan_model import ScanPolicy
from app.source_systems.scan_schemas import Decision
from app.users.model import User


def asset(identifier=1, *, explicit=False, owner=None):
    # Resolved catalogue Assets can carry independent domain and person overrides.
    return Asset(
        id=identifier,
        name=f"table_{identifier}",
        source_system_id=3,
        asset_type=AssetType(id=1, code="table", name="Table"),
        external_qualified_name=f"unity_catalog://s/banking/schema/table_{identifier}",
        effective_data_domain_id=7,
        resolved_domain_kind="domain",
        assignment_mode="explicit" if explicit else "inherited",
        data_domain_id=7 if explicit else None,
        data_owner_id=owner,
        assignment_resolved_at=datetime(2026, 11, 11),
        scan_eligible=True,
    )


@pytest.mark.parametrize(
    "explicit,owner,exception",
    [(False, None, False), (True, None, True), (False, 99, True), (True, 99, True)],
)
def test_transfer_preserves_explicit_domain_and_named_owner(explicit, owner, exception):
    # Confirming a domain transfer does not silently nominate a different responsible person.
    row = asset(explicit=explicit, owner=owner)
    impact = scan_review.describe_asset_impact(
        row, Decision(eligible=True, domain_kind="domain", domain_id=2)
    )
    assert impact.current_domain_id == 7
    assert impact.new_domain_id == (7 if explicit else 2)
    assert impact.proposed_domain_id == 2
    assert bool(impact.ownership_exception) == exception
    assert impact.data_owner_id == owner
    assert row.effective_data_domain_id == 7 and row.data_owner_id == owner


def test_unchanged_assignment_has_no_exception_even_with_owner():
    # Keeping the same domain must not cause unnecessary handover prompts.
    impact = scan_review.describe_asset_impact(
        asset(explicit=True, owner=99),
        Decision(eligible=True, domain_kind="domain", domain_id=7),
    )
    assert impact.ownership_exception is None


@pytest.mark.parametrize("group", [False, True])
@pytest.mark.parametrize(
    "category,expected", [("domain_changes", [1, 3]), ("ownership_exceptions", [2, 3])]
)
def test_both_workflows_page_authorized_impact_and_owner_exceptions(
    monkeypatch, group, category, expected
):
    # Both publication routes include actual retained Assets, while group boundaries hide sibling ownership.
    rows = [asset(1), asset(2, explicit=True), asset(3, owner=99)]
    if group:
        rows.append(asset(4, owner=88))
    db = MagicMock()
    db.scalars.side_effect = [
        rows,
        [User(id=99, username="giulia", firstname="Giulia", lastname="Romano")],
    ]
    source = SourceSystem(id=3, data_domain_id=7, active_scan_policy_id=None)

    def decision(_policy, chain, _default):
        # Model a permitted transfer and a sibling group that must stay undisclosed.
        return Decision(
            eligible=True,
            domain_kind="domain",
            domain_id=2 if _policy == "new" else 7,
            filter_group_id=8 if chain[0].name != "table_4" else 9,
        )

    if group:
        monkeypatch.setattr(
            filter_group_service, "group_for", lambda *_a: (source, None)
        )
        monkeypatch.setattr(
            filter_group_service, "policy_for", lambda *_a: SimpleNamespace(id=1)
        )
        monkeypatch.setattr(
            filter_group_service,
            "evaluation",
            lambda _db, _source, override=None: "new" if override else "old",
        )
        monkeypatch.setattr(filter_group_service, "evaluate", decision)
    else:
        monkeypatch.setattr(
            scan_review.service,
            "policy_settings",
            lambda _db, record: "new" if record else "old",
        )
        monkeypatch.setattr(scan_review, "evaluate", decision)
    monkeypatch.setattr(
        scan_review.service,
        "chain_for_name",
        lambda _s, q, _k, *, registry=None: [SimpleNamespace(name=q.rsplit("/", 1)[1])],
    )
    result = (
        filter_group_service.impacts(
            db, User(id=1, username="administrator"), 3, 8, 1, category, 0, 20
        )
        if group
        else scan_review.asset_impacts(db, source, ScanPolicy(id=1), category, 0, 20)
    )
    assert [r.id for r in result.items] == expected
    assert result.total == 2
    assert next(r for r in result.items if r.id == 3).data_owner_name == "Giulia Romano"
    db.commit.assert_not_called()
    db.flush.assert_not_called()
    db.add.assert_not_called()


def test_existing_unchanged_override_is_not_a_new_ownership_exception():
    # Unrelated or no-op policy publication must not repeat handover prompts for existing overrides.
    row = asset(explicit=True, owner=99)
    previous = Decision(eligible=True, domain_kind="domain", domain_id=2)
    assert (
        scan_review.describe_asset_impact(row, previous, previous).ownership_exception
        is None
    )
