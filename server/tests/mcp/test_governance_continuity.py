"""Verify bounded governance continuity evidence uses current Marketplace assignments."""

import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from agents.tool_context import ToolContext
from fastapi import HTTPException
from pydantic import ValidationError

from app.agent import tools as agent_tools
from app.authorization.principal import AgentPrincipal
from app.mcp.governance_continuity import (
    DataDomainsWithDisabledStewardsInput,
    DataDomainsWithDisabledStewardsResponse,
    DataSourcesWithDisabledOwnersInput,
    DataSourcesWithDisabledOwnersResponse,
    get_data_domains_with_disabled_stewards,
    get_data_sources_with_disabled_asset_owners,
)
from app.users.model import User
from tests.agent.test_agent import state


class Rows[RowT]:
    def __init__(self, rows: list[RowT]) -> None:
        self.rows = rows

    def all(self) -> list[RowT]:
        return self.rows


def owner(
    identity: int,
    *,
    disabled: bool,
    name: str | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=identity,
        is_disabled=disabled,
        display_name=name,
        firstname="",
        lastname="",
        username=f"user-{identity}",
    )


def source_asset(identity: int, *, source_system_id: int = 7) -> SimpleNamespace:
    return SimpleNamespace(
        id=identity,
        name=f"Asset {identity}",
        display_name=None,
        source_system_id=source_system_id,
        status="active",
    )


def source_db(
    assets: list[SimpleNamespace],
    candidates: list[SimpleNamespace],
    users: list[SimpleNamespace],
    *,
    parent_rows: list[tuple[int, int]] | None = None,
) -> MagicMock:
    db = MagicMock()
    system = SimpleNamespace(
        id=7,
        name="Customer warehouse",
        is_active=True,
        data_domain_id=None,
    )
    db.scalars.side_effect = [[system], assets, users]
    db.execute.side_effect = [Rows(candidates), Rows(parent_rows or [])]
    return db


def test_source_insight_deduplicates_owners_and_keeps_unowned_assets_separate() -> None:
    assets = [source_asset(1), source_asset(2), source_asset(3)]
    db = source_db(
        assets,
        [
            SimpleNamespace(id=1, data_owner_id=21, name="Asset 1", display_name=None),
            SimpleNamespace(id=2, data_owner_id=21, name="Asset 2", display_name=None),
            SimpleNamespace(
                id=3, data_owner_id=None, name="Asset 3", display_name=None
            ),
        ],
        [owner(21, disabled=True, name="Disabled owner")],
    )

    result = get_data_sources_with_disabled_asset_owners(
        db, User(id=1, role="admin"), DataSourcesWithDisabledOwnersInput()
    )

    item = result.items[0]
    assert item.total_linked_active_assets == 3
    assert item.assets_with_disabled_owners == 2
    assert item.percentage_assets_with_disabled_owners == Decimal("66.67")
    assert item.distinct_disabled_owners == 1
    assert item.unowned_assets == 1
    assert item.evidence[0].owner_name == "Disabled owner"
    assert item.evidence[0].ownership_type == "direct"
    assert item.assets_with_inactive_owners is None
    assert item.distinct_inactive_owners is None
    assert result.metadata.threshold_used == 2
    assert result.metadata.inactive_status_supported is False
    assert "inactive" in result.metadata.unsupported_statuses
    assert "Each active Asset counts once" in result.metadata.deduplication_basis
    active_asset_query = db.scalars.call_args_list[1].args[0]
    assert "active" in active_asset_query.compile().params.values()


def test_source_insight_resolves_and_deduplicates_nearest_inherited_owners() -> None:
    db = source_db(
        [source_asset(1)],
        [SimpleNamespace(id=1, data_owner_id=None, name="Child", display_name=None)],
        [owner(21, disabled=True, name="Disabled owner")],
        parent_rows=[(1, 10), (1, 11)],
    )
    db.execute.side_effect = [
        Rows(
            [SimpleNamespace(id=1, data_owner_id=None, name="Child", display_name=None)]
        ),
        Rows(
            [
                (1, 10),
                (1, 11),
            ]
        ),
        Rows(
            [
                SimpleNamespace(
                    id=10, data_owner_id=21, name="Container A", display_name=None
                ),
                SimpleNamespace(
                    id=11, data_owner_id=21, name="Container B", display_name=None
                ),
            ]
        ),
    ]

    result = get_data_sources_with_disabled_asset_owners(
        db,
        User(id=1, role="admin"),
        DataSourcesWithDisabledOwnersInput(minimum_affected_assets=1),
    )

    item = result.items[0]
    assert item.assets_with_disabled_owners == 1
    assert item.distinct_disabled_owners == 1
    assert len(item.evidence) == 1
    assert item.evidence[0].ownership_type == "inherited"
    assert item.evidence[0].owner_assignment_asset_id == 10
    assert item.evidence[0].owner_assignment_asset_name == "Container A"


def test_source_insight_reports_conflicting_nearest_owners_without_inflating_assets() -> (
    None
):
    db = source_db(
        [source_asset(1)],
        [SimpleNamespace(id=1, data_owner_id=None, name="Child", display_name=None)],
        [owner(21, disabled=True), owner(22, disabled=False)],
        parent_rows=[(1, 10), (1, 11)],
    )
    db.execute.side_effect = [
        Rows(
            [SimpleNamespace(id=1, data_owner_id=None, name="Child", display_name=None)]
        ),
        Rows([(1, 10), (1, 11)]),
        Rows(
            [
                SimpleNamespace(
                    id=10, data_owner_id=21, name="Parent A", display_name=None
                ),
                SimpleNamespace(
                    id=11, data_owner_id=22, name="Parent B", display_name=None
                ),
            ]
        ),
    ]

    result = get_data_sources_with_disabled_asset_owners(
        db,
        User(id=1, role="admin"),
        DataSourcesWithDisabledOwnersInput(minimum_affected_assets=1),
    )

    item = result.items[0]
    assert item.assets_with_disabled_owners == 1
    assert item.distinct_disabled_owners == 1
    assert item.distinct_enabled_owners == 1
    assert item.unowned_assets == 0
    assert len(item.evidence) == 1
    assert item.evidence[0].owner_assignment_asset_id == 10


def test_source_insight_returns_empty_when_default_threshold_is_not_met() -> None:
    db = source_db(
        [source_asset(1)],
        [SimpleNamespace(id=1, data_owner_id=21, name="Asset 1", display_name=None)],
        [owner(21, disabled=True)],
    )

    result = get_data_sources_with_disabled_asset_owners(
        db, User(id=1, role="admin"), DataSourcesWithDisabledOwnersInput()
    )

    assert result.items == []
    assert result.metadata.total == 0


def test_source_insight_does_not_report_unknown_owner_as_unowned_or_disabled() -> None:
    assets = [source_asset(1), source_asset(2)]
    db = source_db(
        assets,
        [
            SimpleNamespace(id=1, data_owner_id=21, name="Asset 1", display_name=None),
            SimpleNamespace(id=2, data_owner_id=22, name="Asset 2", display_name=None),
        ],
        [owner(21, disabled=True)],
    )

    result = get_data_sources_with_disabled_asset_owners(
        db,
        User(id=1, role="admin"),
        DataSourcesWithDisabledOwnersInput(minimum_affected_assets=1),
    )

    item = result.items[0]
    assert item.assets_with_disabled_owners == 1
    assert item.unowned_assets == 0
    assert item.owner_status_unavailable_assets == 1


def test_source_insight_evidence_is_truncated_without_truncating_counts() -> None:
    assets = [source_asset(identity) for identity in range(1, 12)]
    db = source_db(
        assets,
        [
            SimpleNamespace(
                id=asset.id,
                data_owner_id=21,
                name=asset.name,
                display_name=None,
            )
            for asset in assets
        ],
        [owner(21, disabled=True)],
    )

    result = get_data_sources_with_disabled_asset_owners(
        db,
        User(id=1, role="admin"),
        DataSourcesWithDisabledOwnersInput(minimum_affected_assets=1),
    )

    assert result.items[0].assets_with_disabled_owners == 11
    assert len(result.items[0].evidence) == 10
    assert result.items[0].evidence_truncated is True


def test_domain_insight_deduplicates_people_and_reports_remaining_enabled_coverage() -> (
    None
):
    domain = SimpleNamespace(id=9, name="Customer", description="Customer data")
    disabled = owner(21, disabled=True, name="Steward One")
    enabled = owner(22, disabled=False, name="Steward Two")
    assignments = [
        (SimpleNamespace(id=1, domain_id=9, role="steward"), disabled),
        (SimpleNamespace(id=2, domain_id=9, role="lead_data_steward"), disabled),
        (SimpleNamespace(id=3, domain_id=9, role="lead_data_steward"), enabled),
    ]
    db = MagicMock()
    db.scalars.return_value = [domain]
    db.execute.return_value = assignments

    result = get_data_domains_with_disabled_stewards(
        db, User(id=1, role="admin"), DataDomainsWithDisabledStewardsInput()
    )

    item = result.items[0]
    assert item.total_data_steward_assignments == 1
    assert item.total_lead_data_steward_assignments == 2
    assert item.disabled_data_steward_assignments == 1
    assert item.disabled_lead_data_steward_assignments == 1
    assert item.affected_role_assignments == 2
    assert item.affected_people == 1
    assert item.has_enabled_lead_data_steward is True
    assert item.has_enabled_data_steward_or_lead is True
    assert item.inactive_data_steward_assignments is None
    assert [row.assignment_id for row in item.evidence] == [1, 2]
    assert result.metadata.threshold_used == 2
    assert (
        "Each direct role assignment counts once" in result.metadata.deduplication_basis
    )


def test_domain_insight_does_not_claim_coverage_without_enabled_assignments() -> None:
    domain = SimpleNamespace(id=9, name="Customer", description="Customer data")
    disabled = owner(21, disabled=True)
    db = MagicMock()
    db.scalars.return_value = [domain]
    db.execute.return_value = [
        (SimpleNamespace(id=1, domain_id=9, role="lead_data_steward"), disabled),
        (SimpleNamespace(id=2, domain_id=9, role="steward"), disabled),
    ]

    result = get_data_domains_with_disabled_stewards(
        db, User(id=1, role="admin"), DataDomainsWithDisabledStewardsInput()
    )

    item = result.items[0]
    assert item.has_enabled_lead_data_steward is False
    assert item.has_enabled_data_steward_or_lead is False


def test_domain_insight_excludes_non_steward_roles_and_ranks_ties_deterministically() -> (
    None
):
    domains = [
        SimpleNamespace(id=9, name="Zulu", description=""),
        SimpleNamespace(id=8, name="Alpha", description=""),
    ]
    disabled = owner(21, disabled=True)
    db = MagicMock()
    db.scalars.return_value = domains
    db.execute.return_value = [
        (SimpleNamespace(id=1, domain_id=9, role="steward"), disabled),
        (SimpleNamespace(id=2, domain_id=8, role="lead_data_steward"), disabled),
    ]

    result = get_data_domains_with_disabled_stewards(
        db,
        User(id=1, role="admin"),
        DataDomainsWithDisabledStewardsInput(minimum_affected_role_assignments=1),
    )

    assert [item.data_domain_name for item in result.items] == ["Alpha", "Zulu"]
    query = db.execute.call_args.args[0]
    assert ["steward", "lead_data_steward"] in query.compile().params.values()


def test_domain_insight_returns_empty_below_default_threshold() -> None:
    domain = SimpleNamespace(id=9, name="Customer", description="")
    db = MagicMock()
    db.scalars.return_value = [domain]
    db.execute.return_value = [
        (SimpleNamespace(id=1, domain_id=9, role="steward"), owner(21, disabled=True))
    ]

    result = get_data_domains_with_disabled_stewards(
        db, User(id=1, role="admin"), DataDomainsWithDisabledStewardsInput()
    )

    assert result.items == []
    assert result.metadata.total == 0


@pytest.mark.parametrize(
    "model, values",
    [
        (DataSourcesWithDisabledOwnersInput, {"minimum_affected_assets": 0}),
        (DataSourcesWithDisabledOwnersInput, {"minimum_affected_assets": -1}),
        (
            DataSourcesWithDisabledOwnersInput,
            {"minimum_affected_assets": 5001},
        ),
        (DataSourcesWithDisabledOwnersInput, {"limit": 0}),
        (DataSourcesWithDisabledOwnersInput, {"offset": -1}),
        (
            DataDomainsWithDisabledStewardsInput,
            {"minimum_affected_role_assignments": 0},
        ),
        (
            DataDomainsWithDisabledStewardsInput,
            {"minimum_affected_role_assignments": 5001},
        ),
        (DataDomainsWithDisabledStewardsInput, {"limit": 51}),
        (DataDomainsWithDisabledStewardsInput, {"unexpected": True}),
    ],
)
def test_continuity_inputs_reject_invalid_bounds_and_unknown_fields(model, values):
    with pytest.raises(ValidationError):
        model.model_validate(values)


def test_enterprise_authorization_precedes_database_queries() -> None:
    db = MagicMock()
    with pytest.raises(HTTPException) as denied:
        get_data_sources_with_disabled_asset_owners(
            db, User(id=2, role="guest"), DataSourcesWithDisabledOwnersInput()
        )
    assert denied.value.status_code == 403
    db.scalars.assert_not_called()

    agent = AgentPrincipal(
        agent_id=1,
        credential_id=2,
        name="Scoped agent",
        domain_id=3,
        domain_role="reader",
        permissions=frozenset({"data_management_maturity:read"}),
    )
    with pytest.raises(HTTPException) as denied_agent:
        get_data_domains_with_disabled_stewards(
            db, agent, DataDomainsWithDisabledStewardsInput()
        )
    assert denied_agent.value.status_code == 403
    db.scalars.assert_not_called()


def test_native_agent_tools_attach_evidence_to_clickable_governance_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        from app.mcp.governance_continuity import (
            ContinuityMetadata,
            DataDomainContinuityItem,
            DataSourceContinuityItem,
            OwnershipEvidence,
            StewardshipEvidence,
        )

        source_response = DataSourcesWithDisabledOwnersResponse(
            items=[
                DataSourceContinuityItem(
                    source_system_id=7,
                    source_system_name="Customer warehouse",
                    source_system_url="#source-systems/7",
                    source_system_is_active=True,
                    total_linked_active_assets=2,
                    assets_with_disabled_owners=2,
                    percentage_assets_with_disabled_owners=Decimal("100.00"),
                    distinct_disabled_owners=1,
                    distinct_enabled_owners=0,
                    unowned_assets=0,
                    owner_status_unavailable_assets=0,
                    evidence=[
                        OwnershipEvidence(
                            asset_id=10,
                            asset_name="Customer table",
                            asset_url="#assets/10",
                            owner_id=21,
                            owner_name="Disabled owner",
                            owner_status="disabled",
                            ownership_type="direct",
                            owner_assignment_asset_id=10,
                            owner_assignment_asset_name="Customer table",
                        )
                    ],
                    evidence_truncated=False,
                    recommendation="Review the assignment.",
                )
            ],
            metadata=ContinuityMetadata(
                threshold_used=2,
                filters_applied={"source_system_id": None, "data_domain_id": None},
                statuses_counted=["disabled"],
                unsupported_statuses=["inactive"],
                deduplication_basis="Distinct active Assets and owners.",
                total=1,
                limit=25,
                offset=0,
                returned=1,
                has_more=False,
                generated_at=datetime(2026, 10, 28, 12, 0, tzinfo=UTC),
            ),
            limitations=["Inactive status is unsupported."],
        )
        domain_response = DataDomainsWithDisabledStewardsResponse(
            items=[
                DataDomainContinuityItem(
                    data_domain_id=9,
                    data_domain_name="Customer",
                    data_domain_url="#domains/9",
                    total_data_steward_assignments=2,
                    total_lead_data_steward_assignments=0,
                    disabled_data_steward_assignments=2,
                    disabled_lead_data_steward_assignments=0,
                    enabled_data_steward_assignments=0,
                    enabled_lead_data_steward_assignments=0,
                    affected_people=1,
                    affected_role_assignments=2,
                    has_enabled_lead_data_steward=False,
                    has_enabled_data_steward_or_lead=False,
                    evidence=[
                        StewardshipEvidence(
                            assignment_id=11,
                            user_id=21,
                            user_name="Disabled owner",
                            user_status="disabled",
                            role="steward",
                            role_label="Data Steward",
                        )
                    ],
                    evidence_truncated=False,
                    recommendation="Review the assignments.",
                )
            ],
            metadata=ContinuityMetadata(
                threshold_used=2,
                filters_applied={"data_domain_id": None},
                statuses_counted=["disabled"],
                unsupported_statuses=["inactive"],
                deduplication_basis="Distinct direct assignments and people.",
                total=1,
                limit=25,
                offset=0,
                returned=1,
                has_more=False,
                generated_at=datetime(2026, 10, 28, 12, 0, tzinfo=UTC),
            ),
            limitations=["Inactive status is unsupported."],
        )
        monkeypatch.setattr(
            agent_tools,
            "data_sources_with_disabled_owners",
            lambda *_args: source_response,
        )
        monkeypatch.setattr(
            agent_tools,
            "data_domains_with_disabled_stewards",
            lambda *_args: domain_response,
        )
        context = state()
        tools_by_name = {
            tool.name: tool
            for tool in agent_tools.tool_registry()
            if tool.name
            in {
                "source_system_list_disabled_asset_owners",
                "data_domain_list_disabled_stewards",
            }
        }
        for name, args, expected_source in (
            (
                "source_system_list_disabled_asset_owners",
                {"input": {}},
                "source_system:7",
            ),
            (
                "data_domain_list_disabled_stewards",
                {"input": {}},
                "data_domain:9",
            ),
        ):
            tool = tools_by_name[name]
            serialized = json.dumps(args)
            output = json.loads(
                await tool.on_invoke_tool(
                    ToolContext(
                        context,
                        tool_name=tool.name,
                        tool_call_id=name,
                        tool_arguments=serialized,
                    ),
                    serialized,
                )
            )
            assert output["records"][0]["source"] == expected_source
            assert output["records"][0]["details"]["evidence"]
            assert output["metadata"]["threshold_used"] == 2
        assert set(context.sources) == {"source_system:7", "data_domain:9"}

    asyncio.run(scenario())
